declare module 'virtual:i18n-locale-files' {
  import type { Locale } from '@/i18n/locale'

  /** File-name namespaces (kebab-case, without `.json`) emitted by the active build. */
  export const availableFileNamespaces: ReadonlySet<string>
  /** Where the translation files of each locale start. See `plugins/vite/i18n-locale-files.ts`. */
  const urlPrefixes: Record<Locale, string>
  export default urlPrefixes
}
