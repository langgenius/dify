import type { Plugin } from 'vite'
import fs from 'node:fs/promises'
import path from 'node:path'
import { camelCase } from 'es-toolkit/string'
import { normalizePath } from 'vite'

const LOADERS_ID = 'virtual:i18n-locale-bundles'
const BUNDLE_PREFIX = 'virtual:i18n-locale-bundle/'

/** Whether `id` is a generated bundle module, which holds messages but no translation usage. */
export const isLocaleBundleModule = (id: string) => id.startsWith('\0virtual:i18n-locale-bundle')

/** The locale whose messages the module `id` holds, if it is a generated bundle. */
export const getBundledLocale = (id: string) =>
  id.startsWith(`\0${BUNDLE_PREFIX}`) ? id.slice(BUNDLE_PREFIX.length + 1) : undefined

type Messages = Record<string, string>

type LocaleBundlesOptions = {
  /** Directory with one folder of namespace JSON files per locale. */
  localesDir: string
  locales: readonly string[]
  defaultLocale: string
  /** Namespaces translated for some locales only, keyed by file name. */
  partialNamespaceLocales?: Readonly<Record<string, readonly string[]>>
}

/** Fills messages the locale has not translated yet, including the plural forms it needs. */
export function fillMissingMessages(messages: Messages, source: Messages, locale: string) {
  const filled = { ...messages }
  const { pluralCategories } = new Intl.PluralRules(locale).resolvedOptions()
  for (const [key, message] of Object.entries(source)) {
    if (key.endsWith('_other')) {
      const base = key.slice(0, -'other'.length)
      for (const category of pluralCategories) filled[`${base}${category}`] ??= message
    }
    filled[key] ??= message
  }
  return filled
}

/**
 * Fills the untranslated messages of every locale with English at build time, so a locale never
 * needs English files as well. This covers the single namespace files and the generated modules that
 * hold every namespace of a locale.
 */
export function i18nLocaleBundlesPlugin({
  localesDir,
  locales,
  defaultLocale,
  partialNamespaceLocales = {},
}: LocaleBundlesOptions): Plugin {
  const readMessages = async (locale: string, fileName: string): Promise<Messages> =>
    JSON.parse(await fs.readFile(path.join(localesDir, locale, fileName), 'utf8'))

  const readFilledMessages = async (locale: string, fileName: string) => {
    const source = await readMessages(defaultLocale, fileName)
    if (locale === defaultLocale) return source
    const isTranslated =
      partialNamespaceLocales[path.basename(fileName, '.json')]?.includes(locale) ?? true
    const messages = isTranslated ? await readMessages(locale, fileName) : {}
    return fillMissingMessages(messages, source, locale)
  }

  const localesRoot = `${normalizePath(localesDir)}/`
  /** The locale and file name of a namespace file, or nothing for any other module. */
  const parseNamespaceFile = (id: string) => {
    if (!id.startsWith(localesRoot) || !id.endsWith('.json')) return
    const [locale, fileName, ...rest] = id.slice(localesRoot.length).split('/')
    if (locale && fileName && rest.length === 0) return { locale, fileName }
  }

  return {
    name: 'dify-i18n-locale-bundles',
    resolveId(id) {
      if (id === LOADERS_ID || id.startsWith(BUNDLE_PREFIX)) return `\0${id}`
    },
    async load(id) {
      if (id === `\0${LOADERS_ID}`) {
        const loaders = locales.map(
          (locale) =>
            `${JSON.stringify(locale)}: () => import(${JSON.stringify(BUNDLE_PREFIX + locale)}),`,
        )
        return `export default {\n${loaders.join('\n')}\n}\n`
      }
      const file = parseNamespaceFile(id)
      if (file) {
        if (file.locale === defaultLocale) return
        this.addWatchFile(normalizePath(path.join(localesDir, defaultLocale, file.fileName)))
        return JSON.stringify(await readFilledMessages(file.locale, file.fileName))
      }

      const locale = getBundledLocale(id)
      if (locale === undefined) return

      const fileNames = (await fs.readdir(path.join(localesDir, defaultLocale))).filter((name) =>
        name.endsWith('.json'),
      )
      const namespaces = await Promise.all(
        fileNames.map(async (fileName) => {
          for (const source of new Set([locale, defaultLocale]))
            this.addWatchFile(normalizePath(path.join(localesDir, source, fileName)))
          const namespace = camelCase(path.basename(fileName, '.json'))
          return [namespace, await readFilledMessages(locale, fileName)] as const
        }),
      )
      const json = JSON.stringify(Object.fromEntries(namespaces))
      // Browsers parse a JSON string faster than an object literal of this size.
      return `export default JSON.parse(${JSON.stringify(json)})\n`
    },
  }
}
