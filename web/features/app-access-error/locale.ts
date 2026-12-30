import type { Locale } from '@/i18n/locale'
import type { WebAppAddress } from '@/service/webapp-address'
import { match } from '@formatjs/intl-localematcher'
import { useLocalStorage, useSetLocalStorage } from 'foxact/use-local-storage'
import { useEffect } from 'react'
import { LanguagesSupported } from '@/i18n/language'
import { canonicalizeLanguageTag, supportedLocales } from '@/i18n/locale'
import { getWebAppScopeKey } from '@/service/webapp-address'

export function getBrowserLocale(preferences: readonly string[]): Locale {
  const valid = preferences.filter((language) => {
    try {
      return Intl.getCanonicalLocales(language).length > 0
    } catch {
      return false
    }
  })
  return match(valid, LanguagesSupported, 'en-US') as Locale
}

// A denied visit has no site payload. Keep only the language for the same published app.
const languageKey = (address: WebAppAddress) => `webapp-language:${getWebAppScopeKey(address)}`

export function useRememberWebAppLanguage(address: WebAppAddress, language?: string) {
  const save = useSetLocalStorage<string>(languageKey(address), { raw: true })
  useEffect(() => {
    if (!language) return
    const canonical = canonicalizeLanguageTag(language)
    const locale = supportedLocales.find((value) => value === canonical)
    if (locale) save(locale)
  }, [language, save])
}

export function usePreviousWebAppLanguage(address: WebAppAddress) {
  const [saved] = useLocalStorage<string>(languageKey(address), undefined, { raw: true })
  return supportedLocales.find((value) => value === saved)
}
