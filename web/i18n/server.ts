import type { Locale } from './locale'
import type { Namespace } from './resources'
import { getRootI18n } from './instance'

/** Translates outside React, such as for page titles, in the language the application shows. */
export async function getTranslation<const T extends Namespace>(ns: T) {
  const i18n = getRootI18n()
  await i18n.loadNamespaces(ns)
  return { t: i18n.getFixedT<T>(null, ns) }
}

export async function getLocaleOnServer(): Promise<Locale> {
  return getRootI18n().language as Locale
}
