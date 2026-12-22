import type { Locale } from './locale'
import type { Namespace, NamespaceInFileName } from './resources'
import { match } from '@formatjs/intl-localematcher'
import { createInstance } from 'i18next'
import resourcesToBackend from 'i18next-resources-to-backend'
import Cookies from 'js-cookie'
import { getI18n } from 'react-i18next'
import { initReactI18next } from 'react-i18next/initReactI18next'
import { LOCALE_COOKIE_NAME } from '@/config'
import { loadI18nResource } from './load-resource'
import { canonicalizeLanguageTag, defaultLocale, supportedLocales } from './locale'
import { getInitOptions } from './settings'

const cachedInstances = new Map<Locale, Promise<ReturnType<typeof createInstance>>>()

function getOrCreateI18next(lng: Locale) {
  const existing = cachedInstances.get(lng)
  if (existing) return existing

  const promise = (async () => {
    const instance = createInstance()
    await instance
      .use(initReactI18next)
      .use(
        resourcesToBackend((language: Locale, namespace: Namespace | NamespaceInFileName) =>
          loadI18nResource(language, namespace),
        ),
      )
      .init({
        ...getInitOptions([]),
        lng,
      })
    return instance
  })()

  cachedInstances.set(lng, promise)
  return promise
}

export function getInitialClientLocale(): Locale {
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

export async function getTranslation<
  const T extends Namespace | readonly [Namespace, ...Namespace[]],
>(lng: Locale, ns: T) {
  const active = getI18n()
  const namespaces = typeof ns === 'string' ? [ns] : Array.from(ns)

  if (active && active.isInitialized && active.language === lng) {
    await active.loadNamespaces(namespaces)
    return {
      t: active.getFixedT<T>(lng, ns),
      i18n: active,
    }
  }

  const i18nextInstance = await getOrCreateI18next(lng)
  await i18nextInstance.loadNamespaces(namespaces)

  return {
    t: i18nextInstance.getFixedT<T>(lng, ns),
    i18n: i18nextInstance,
  }
}

export async function getLocaleOnServer(): Promise<Locale> {
  const active = getI18n()
  if (active?.isInitialized && active.language) {
    const canonical = canonicalizeLanguageTag(active.language)
    if (canonical && (supportedLocales as readonly string[]).includes(canonical))
      return canonical as Locale
  }
  return getInitialClientLocale()
}
