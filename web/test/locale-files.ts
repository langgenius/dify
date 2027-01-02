import type { Messages } from '@/i18n/locale-files'
import { camelCase } from 'es-toolkit/string'

const files = import.meta.glob<Messages>('../i18n/locales/*/*.json', { import: 'default' })

/** Replaces `@/i18n/locale-files` with the real translations where no server answers requests. */
export const fetchNamespace = (locale: string, fileNamespace: string) =>
  files[`../i18n/locales/${locale}/${fileNamespace}.json`]!()

export const fetchLocaleBundle = async (locale: string) =>
  Object.fromEntries(
    await Promise.all(
      Object.entries(files)
        .filter(([file]) => file.startsWith(`../i18n/locales/${locale}/`))
        .map(async ([file, load]) => [
          camelCase(file.slice(file.lastIndexOf('/') + 1, -'.json'.length)),
          await load(),
        ]),
    ),
  )
