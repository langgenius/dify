import type { Locale } from '../../i18n/locale'

/** Namespaces translated for some locales only. Every other locale uses the English file. */
export const partialNamespaceLocales: Readonly<Record<string, readonly Locale[]>> = {
  contacts: ['en-US', 'zh-Hans'],
  permissionDescriptions: ['en-US', 'zh-Hans'],
}
