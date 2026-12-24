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
 * Serves every namespace of a locale as one module. Untranslated messages are filled with English at
 * build time, so a locale never needs the English bundle as well.
 */
export function i18nLocaleBundlesPlugin({
  localesDir,
  locales,
  defaultLocale,
  partialNamespaceLocales = {},
}: LocaleBundlesOptions): Plugin {
  const readMessages = async (locale: string, fileName: string): Promise<Messages> =>
    JSON.parse(await fs.readFile(path.join(localesDir, locale, fileName), 'utf8'))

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
      const locale = getBundledLocale(id)
      if (locale === undefined) return

      const fileNames = (await fs.readdir(path.join(localesDir, defaultLocale))).filter((name) =>
        name.endsWith('.json'),
      )
      const namespaces = await Promise.all(
        fileNames.map(async (fileName) => {
          const namespace = path.basename(fileName, '.json')
          const isTranslated = partialNamespaceLocales[namespace]?.includes(locale) ?? true
          for (const source of new Set([locale, defaultLocale]))
            this.addWatchFile(normalizePath(path.join(localesDir, source, fileName)))
          const source = await readMessages(defaultLocale, fileName)
          const messages =
            locale === defaultLocale || !isTranslated
              ? source
              : fillMissingMessages(await readMessages(locale, fileName), source, locale)
          return [camelCase(namespace), messages] as const
        }),
      )
      const json = JSON.stringify(Object.fromEntries(namespaces))
      // Browsers parse a JSON string faster than an object literal of this size.
      return `export default JSON.parse(${JSON.stringify(json)})\n`
    },
  }
}
