import type { Locale } from './locale'
import { getRootI18n } from './instance'

export async function getLocaleOnServer(): Promise<Locale> {
  return getRootI18n().language as Locale
}
