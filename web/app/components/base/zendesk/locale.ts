import type { Locale } from '@/i18n/locale'
import { normalizeLocale } from '@/i18n/locale'

// Zendesk Messaging Web Widget locale codes verified against Zendesk's public locales list.
const zendeskLocales = {
  'en-US': 'en-us',
  'zh-Hans': 'zh-cn',
  'zh-Hant': 'zh-tw',
  'pt-BR': 'pt-br',
  'es-ES': 'es-es',
  'fr-FR': 'fr-fr',
  'de-DE': 'de-de',
  'ja-JP': 'ja',
  'ko-KR': 'ko-kr',
  // Zendesk does not ship a Lao locale; fall back explicitly so the widget does not revert to the browser locale.
  'lo-LA': 'en-us',
  'ru-RU': 'ru',
  'it-IT': 'it-it',
  'th-TH': 'th',
  'uk-UA': 'uk-ua',
  'vi-VN': 'vi-vn',
  'ro-RO': 'ro-ro',
  'pl-PL': 'pl-pl',
  'hi-IN': 'hi-in',
  'tr-TR': 'tr',
  'fa-IR': 'fa',
  'sl-SI': 'sl',
  'id-ID': 'id-id',
  'nl-NL': 'nl-nl',
  'ar-TN': 'ar',
  'az-AZ': 'az',
} as const satisfies Record<Locale, string>

export type ZendeskLocale = (typeof zendeskLocales)[Locale]

export function resolveZendeskLocale(locale?: string | null): ZendeskLocale {
  return zendeskLocales[normalizeLocale(locale ?? '')]
}

export function getAppliedLocale(): ZendeskLocale {
  return resolveZendeskLocale(document.documentElement.lang)
}
