declare module 'virtual:i18n-locale-bundles' {
  import type { Locale } from '@/i18n/locale'

  type LocaleBundle = Record<string, Record<string, string>>

  const loaders: Record<Locale, () => Promise<{ default: LocaleBundle }>>
  export default loaders
}
