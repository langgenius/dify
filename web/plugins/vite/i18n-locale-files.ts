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
  /** Directory with one folder of namespace JSON files per locale. */
  localesDir: string
  locales: readonly string[]
  defaultLocale: string
}

/**
 * Serves translations as static JSON: `<locale>.<hash>.json` holds every namespace of a locale, and
 * `<locale>.<hash>/<namespace>.json` a single one. `virtual:i18n-locale-files` maps each locale to
 * the URL both start with. One hash per locale keeps that map small enough for the entry.
 *
 * A build fails when a locale misses a message. The application has no fallback language.
 */
export function i18nLocaleFilesPlugin({
  localesDir,
  locales,
  defaultLocale,
}: LocaleFilesOptions): Plugin {
  let base = '/'
  let isBuild = false
  let builtFiles: Promise<Map<string, Map<string, Messages>>> | undefined

  const listNamespaceFiles = async () =>
    (await fs.readdir(path.join(localesDir, defaultLocale)))
      .filter((name) => name.endsWith('.json'))
      .sort()

  const readMessages = async (locale: string, fileName: string): Promise<Messages> =>
    JSON.parse(await fs.readFile(path.join(localesDir, locale, fileName), 'utf8'))

  const readLocale = async (locale: string, fileNames: readonly string[]) =>
    new Map(
      await Promise.all(
        fileNames.map(async (name) => [name, await readMessages(locale, name)] as const),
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
    const fileNames = await listNamespaceFiles()
    const source = await readLocale(defaultLocale, fileNames)
    const missing: string[] = []
    const files = new Map<string, Map<string, Messages>>()
    for (const locale of locales) {
      const existing = new Set(await fs.readdir(path.join(localesDir, locale)))
      const absent = fileNames.filter((name) => !existing.has(name))
      missing.push(...absent.map((name) => `${locale}/${name}`))

      const present = fileNames.filter((name) => existing.has(name))
      const messagesByFile = await readLocale(locale, present)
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
          `Found ${missing.length} missing translations in ${localesDir}:`,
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
    const paths = await Promise.all(
      Array.from(new Set([defaultLocale, ...locales]), async (locale) => {
        const directory = path.join(localesDir, locale)
        const names = (await fs.readdir(directory)).filter((name) => name.endsWith('.json'))
        return [directory, ...names.map((name) => path.join(directory, name))]
      }),
    )
    return paths.flat().map((watched) => normalizePath(watched))
  }

  const getBuiltFiles = () => (builtFiles ??= readCompleteLocales())

  const getHash = (bundle: string) => createHash('sha256').update(bundle).digest('hex').slice(0, 12)

  /** The current content of `<locale>.json` or `<locale>/<namespace>.json`, if it exists. */
  const readServedFile = async (file: string) => {
    const [, locale, name] = /^([^/]+?)(?:\/([^/]+\.json)|\.json)$/.exec(file) ?? []
    if (!locale || !locales.includes(locale)) return
    const fileNames = await listNamespaceFiles()
    if (!name) return toBundle(await readLocale(locale, fileNames))
    if (fileNames.includes(name)) return JSON.stringify(await readMessages(locale, name))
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
      return `export default ${JSON.stringify(Object.fromEntries(urls))}\n`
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
