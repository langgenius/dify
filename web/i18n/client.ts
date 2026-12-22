'use client'
import Cookies from 'js-cookie'
import { getI18n } from 'react-i18next'
import { LOCALE_COOKIE_NAME } from '@/config'
import { normalizeLocale } from './locale'
import { loadLocaleBundle, usesLocaleBundles } from './locale-bundle'

export const changeLanguage = async (lng?: string) => {
  if (!lng) return
  const i18n = getI18n()
  const locale = normalizeLocale(lng)
  if (usesLocaleBundles(i18n)) await loadLocaleBundle(i18n, locale)
  await i18n.changeLanguage(locale)
}

export const setLocaleOnClient = async (locale: string) => {
  const normalized = normalizeLocale(locale)
  Cookies.set(LOCALE_COOKIE_NAME, normalized, { expires: 365 })
  await changeLanguage(normalized)
}
