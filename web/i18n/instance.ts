import type { i18n as I18nInstance, Resource } from 'i18next'
import type { Locale } from './locale'
import { match } from '@formatjs/intl-localematcher'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import Cookies from 'js-cookie'
import { initReactI18next } from 'react-i18next'
import { LOCALE_COOKIE_NAME } from '@/config'
import { loadI18nResource } from './load-resource'
import { canonicalizeLanguageTag, defaultLocale, supportedLocales } from './locale'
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

function getInitialClientLocale(): Locale {
  const cookieLocale = typeof document !== 'undefined' ? Cookies.get(LOCALE_COOKIE_NAME) : undefined
  const htmlLocale =
    typeof document !== 'undefined' ? document.documentElement.lang || undefined : undefined
  const navigatorLocales =
    typeof navigator !== 'undefined' && navigator.languages?.length
      ? [...navigator.languages]
      : typeof navigator !== 'undefined' && navigator.language
        ? [navigator.language]
        : []

  const candidates = cookieLocale
    ? [cookieLocale]
    : htmlLocale
      ? [htmlLocale, ...navigatorLocales]
      : navigatorLocales

  const languages = candidates.flatMap((language) => {
    const canonical = canonicalizeLanguageTag(language)
    return canonical ? [canonical] : []
  })

  try {
    return match(languages, supportedLocales, defaultLocale) as Locale
  } catch {
    return defaultLocale
  }
}

let rootI18n: I18nInstance | undefined

/** The application's instance. Route loaders fill it before the first render needs it. */
export const getRootI18n = () => (rootI18n ??= createClientI18n(getInitialClientLocale()))
