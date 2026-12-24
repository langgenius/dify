import type { i18n as I18nInstance, Resource } from 'i18next'
import type { Locale } from './locale'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import { initReactI18next } from 'react-i18next'
import { loadI18nResource } from './load-resource'
import { normalizeLocale, supportedLocales } from './locale'
import { getInitOptions } from './settings'

export function createClientI18n(locale: Locale, resource: Resource = {}): I18nInstance {
  const i18n = createInstance()
  void i18n
    .use(initReactI18next)
    .use(resourcesToBackend(loadI18nResource))
    .init({
      ...getInitOptions([]),
      ns: [...new Set(Object.values(resource).flatMap(Object.keys))],
      lng: locale,
      resources: resource,
      supportedLngs: supportedLocales,
      fallbackNS: false,
      react: { useSuspense: true },
    })
  return i18n
}

let rootI18n: I18nInstance | undefined

/**
 * The application's instance. Route loaders fill it before the first render needs it.
 *
 * It starts in the language of the document, which the web server already matched to the locale
 * cookie or the browser's languages (`resolveRequestLocale`).
 */
export const getRootI18n = () =>
  (rootI18n ??= createClientI18n(normalizeLocale(document.documentElement.lang)))
