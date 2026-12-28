import type { Plugin } from 'vite'
import { createHash } from 'node:crypto'
import fs from 'node:fs/promises'
import path from 'node:path'
import { findMissingKeys } from '@dify/tooling/i18n-plurals'
import { camelCase } from 'es-toolkit/string'
import { normalizePath } from 'vite'

const LOCALE_FILES_ID = 'virtual:i18n-locale-files'
const RESOLVED_ID = `\0${LOCALE_FILES_ID}`
/** Inside `assets/`, which the web server and the Cloudflare Worker cache as immutable. */
const OUTPUT_DIR = 'assets/i18n'
const BUNDLE_FILE_RE = /^assets\/i18n\/([^/.]+)\.[^/.]+\.json$/

/** Whether `id` is the generated module, which holds URLs but no translation usage. */
export const isLocaleFilesModule = (id: string) => id === RESOLVED_ID

/** The locale whose namespaces the built `file` holds, if it is a locale bundle. */
export const getBundledLocale = (file: string) => BUNDLE_FILE_RE.exec(file)?.[1]

type Messages = Record<string, string>

type LocaleFilesOptions = {
  /** Single directory with one folder of namespace JSON files per locale. */
  localesDir?: string
  /** One or more directories (e.g. CE + enabled extensions) merged by namespace filename. */
  localesDirs?: readonly string[]
  locales: readonly string[]
  defaultLocale: string
}

/**
 * Serves translations as static JSON: `<locale>.<hash>.json` holds every namespace of a locale, and
 * `<locale>.<hash>/<namespace>.json` a single one. `virtual:i18n-locale-files` maps each locale to
 * the URL both start with. One hash per locale keeps that map small enough for the entry.
 *
 * A build fails when a locale misses a message or when two locale directories define the same
 * namespace file. The application has no fallback language.
 */
export function i18nLocaleFilesPlugin({
  localesDir,
  localesDirs: rawLocalesDirs,
  locales,
  defaultLocale,
}: LocaleFilesOptions): Plugin {
  const localesDirs = rawLocalesDirs ?? (localesDir ? [localesDir] : [])
  let base = '/'
  let isBuild = false
  let builtFiles: Promise<Map<string, Map<string, Messages>>> | undefined

  /** Maps each namespace filename (sorted) to the locales directory that owns it. */
  const listNamespaceOwners = async (): Promise<Map<string, string>> => {
    const owners = new Map<string, string>()
    for (const dir of localesDirs) {
      const names = (await fs.readdir(path.join(dir, defaultLocale)))
        .filter((name) => name.endsWith('.json'))
        .sort()
      for (const name of names) {
        const existing = owners.get(name)
        if (existing) {
          throw new Error(
            `Duplicate i18n namespace file "${name}" found in both ${existing} and ${dir}.`,
          )
        }
        owners.set(name, dir)
      }
    }
    return new Map(Array.from(owners.entries()).sort(([a], [b]) => a.localeCompare(b)))
  }

  const readMessages = async (dir: string, locale: string, fileName: string): Promise<Messages> =>
    JSON.parse(await fs.readFile(path.join(dir, locale, fileName), 'utf8'))

  const readLocale = async (locale: string, owners: ReadonlyMap<string, string>) =>
    new Map(
      await Promise.all(
        Array.from(
          owners.entries(),
          async ([name, dir]) => [name, await readMessages(dir, locale, name)] as const,
        ),
      ),
    )

  const toBundle = (files: ReadonlyMap<string, Messages>) =>
    JSON.stringify(
      Object.fromEntries(
        Array.from(files, ([name, messages]) => [
          camelCase(path.basename(name, '.json')),
          messages,
        ]),
      ),
    )

  const readCompleteLocales = async () => {
    const owners = await listNamespaceOwners()
    const source = await readLocale(defaultLocale, owners)
    const missing: string[] = []
    const files = new Map<string, Map<string, Messages>>()
    for (const locale of locales) {
      const existingByDir = new Map<string, Set<string>>()
      for (const dir of localesDirs) {
        existingByDir.set(dir, new Set(await fs.readdir(path.join(dir, locale))))
      }

      const presentOwners = new Map<string, string>()
      for (const [name, dir] of owners) {
        if (existingByDir.get(dir)?.has(name)) {
          presentOwners.set(name, dir)
        } else {
          missing.push(`${locale}/${name}`)
        }
      }

      const messagesByFile = await readLocale(locale, presentOwners)
      for (const [name, messages] of messagesByFile) {
        const keys = new Set(Object.keys(messages))
        missing.push(
          ...findMissingKeys(Object.keys(source.get(name)!), keys, locale).map(
            (key) => `${locale}/${name}: ${key}`,
          ),
        )
      }
      files.set(locale, messagesByFile)
    }
    if (missing.length)
      throw new Error(
        [
          `Found ${missing.length} missing translations in ${localesDirs.join(', ')}:`,
          ...missing.map((item) => `  - ${item}`),
        ].join('\n'),
      )
    return files
  }

  /**
   * Translations are not imported, so a watching build learns about edits only from this list. A
   * file that does not exist cannot be watched; the locale directories report when one is added.
   */
  const listWatchedPaths = async () => {
    const allLocales = Array.from(new Set([defaultLocale, ...locales]))
    const paths = await Promise.all(
      localesDirs.flatMap((dir) =>
        allLocales.map(async (locale) => {
          const directory = path.join(dir, locale)
          const names = (await fs.readdir(directory)).filter((name) => name.endsWith('.json'))
          return [directory, ...names.map((name) => path.join(directory, name))]
        }),
      ),
    )
    return paths.flat().map((watched) => normalizePath(watched))
  }

  const getBuiltFiles = () => (builtFiles ??= readCompleteLocales())

  const getHash = (bundle: string) => createHash('sha256').update(bundle).digest('hex').slice(0, 12)

  /** The current content of `<locale>.json` or `<locale>/<namespace>.json`, if it exists. */
  const readServedFile = async (file: string) => {
    const [, locale, name] = /^([^/]+?)(?:\/([^/]+\.json)|\.json)$/.exec(file) ?? []
    if (!locale || !locales.includes(locale)) return
    const owners = await listNamespaceOwners()
    if (!name) return toBundle(await readLocale(locale, owners))
    const ownerDir = owners.get(name)
    if (ownerDir) return JSON.stringify(await readMessages(ownerDir, locale, name))
  }

  return {
    name: 'dify-i18n-locale-files',
    configResolved(config) {
      base = config.base
      isBuild = config.command === 'build'
    },
    async buildStart() {
      if (!isBuild) return
      if (this.meta.watchMode) {
        builtFiles = undefined
        // Before the check below, so that completing a translation builds again after it failed.
        for (const watched of await listWatchedPaths()) this.addWatchFile(watched)
      }
      const files = await getBuiltFiles()
      if (this.environment.name !== 'client') return

      for (const [locale, messagesByFile] of files) {
        const bundle = toBundle(messagesByFile)
        const prefix = `${OUTPUT_DIR}/${locale}.${getHash(bundle)}`
        this.emitFile({ type: 'asset', fileName: `${prefix}.json`, source: bundle })
        for (const [name, messages] of messagesByFile)
          this.emitFile({
            type: 'asset',
            fileName: `${prefix}/${name}`,
            source: JSON.stringify(messages),
          })
      }
    },
    resolveId(id) {
      if (id === LOCALE_FILES_ID) return RESOLVED_ID
    },
    async load(id) {
      if (id !== RESOLVED_ID) return
      // Also ties the files to this module, whose URLs change with their content.
      if (isBuild && this.meta.watchMode)
        for (const watched of await listWatchedPaths()) this.addWatchFile(watched)
      const files = isBuild ? await getBuiltFiles() : undefined
      const urls = locales.map((locale) => {
        const messagesByFile = files?.get(locale)
        const hash = messagesByFile ? `.${getHash(toBundle(messagesByFile))}` : ''
        return [locale, `${base}${OUTPUT_DIR}/${locale}${hash}`]
      })
      const owners = await listNamespaceOwners()
      const fileNamespaces = Array.from(owners.keys(), (name) => name.slice(0, -'.json'.length))
      return [
        `export const availableFileNamespaces = new Set(${JSON.stringify(fileNamespaces)})`,
        `export default ${JSON.stringify(Object.fromEntries(urls))}`,
        '',
      ].join('\n')
    },
    configureServer(server) {
      const urlPrefix = `${base}${OUTPUT_DIR}/`
      server.middlewares.use((req, res, next) => {
        const pathname = req.url?.split('?')[0]
        if (!pathname?.startsWith(urlPrefix)) return next()
        readServedFile(pathname.slice(urlPrefix.length)).then((body) => {
          res.statusCode = body === undefined ? 404 : 200
          res.setHeader('Content-Type', 'application/json')
          res.setHeader('Cache-Control', 'no-cache')
          res.end(body)
        }, next)
      })
    },
  }
}
