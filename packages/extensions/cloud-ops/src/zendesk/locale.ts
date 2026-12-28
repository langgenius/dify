import type { Locale } from '@dify/web-sdk/utils'
import { normalizeLocale } from '@dify/web-sdk/utils'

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
  'ru-RU': 'ru',
  'it-IT': 'it-it',
  'th-TH': 'th',
  'vi-VN': 'vi-vn',
  'ro-RO': 'ro-ro',
  'pl-PL': 'pl-pl',
  'tr-TR': 'tr',
  'id-ID': 'id-id',
  'nl-NL': 'nl-nl',
  'ar-TN': 'ar',
} as const satisfies Record<Locale, string>

export type ZendeskLocale = (typeof zendeskLocales)[Locale]

export function resolveZendeskLocale(locale?: string | null): ZendeskLocale {
  return zendeskLocales[normalizeLocale(locale ?? '')]
}

export function getAppliedLocale(): ZendeskLocale {
  return resolveZendeskLocale(document.documentElement.lang)
}
