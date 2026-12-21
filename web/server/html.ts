import { match } from '@formatjs/intl-localematcher'
import Negotiator from 'negotiator'
import { LOCALE_COOKIE_NAME } from '../config'
import { getDatasetMap } from '../env'
import { canonicalizeLanguageTag, defaultLocale, supportedLocales } from '../i18n/locale'

const RTL_LOCALES = new Set(['ar', 'ar-TN', 'fa', 'he', 'ur'])

function escapeAttr(value: string): string {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('"', '&quot;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
}

function parseCookieHeader(cookieHeader: string | null | undefined): Record<string, string> {
  if (!cookieHeader) return {}
  const result: Record<string, string> = {}
  for (const part of cookieHeader.split(';')) {
    const eqIndex = part.indexOf('=')
    if (eqIndex === -1) continue
    const key = part.slice(0, eqIndex).trim()
    const rawVal = part.slice(eqIndex + 1).trim()
    if (!key) continue
    try {
      result[key] = decodeURIComponent(rawVal)
    } catch {
      result[key] = rawVal
    }
  }
  return result
}

export function resolveRequestLocale(requestHeaders?: Pick<Headers, 'get'>): string {
  if (!requestHeaders) return defaultLocale
  const cookies = parseCookieHeader(requestHeaders.get('cookie'))
  const cookieLocale = cookies[LOCALE_COOKIE_NAME]
  const requestedLanguages = cookieLocale
    ? [cookieLocale]
    : new Negotiator({
        headers: { 'accept-language': requestHeaders.get('accept-language') ?? '' },
      }).languages()

  const canonicalLanguages = requestedLanguages.flatMap((language) => {
    const canonical = canonicalizeLanguageTag(language)
    return canonical ? [canonical] : []
  })

  try {
    return match(canonicalLanguages, supportedLocales, defaultLocale)
  } catch {
    return defaultLocale
  }
}

function getLocaleDirection(locale: string): 'ltr' | 'rtl' {
  const primary = locale.split('-')[0] ?? locale
  return RTL_LOCALES.has(locale) || RTL_LOCALES.has(primary) ? 'rtl' : 'ltr'
}

type InjectSpaHtmlOptions = {
  locale?: string
  nonce?: string
  extraAttributes?: Record<string, string | undefined>
}

export function injectSpaHtmlRuntime(html: string, options: InjectSpaHtmlOptions = {}): string {
  const locale = options.locale ?? defaultLocale
  const dir = getLocaleDirection(locale)
  const datasetMap = getDatasetMap()

  const attrMap = new Map<string, string>([
    ['lang', locale],
    ['dir', dir],
  ])

  for (const [attrName, rawValue] of Object.entries(datasetMap)) {
    if (rawValue === undefined || rawValue === null) continue
    attrMap.set(attrName, String(rawValue))
  }

  if (options.nonce) {
    attrMap.set('data-csp-nonce', options.nonce)
  }

  if (options.extraAttributes) {
    for (const [attrName, rawValue] of Object.entries(options.extraAttributes)) {
      if (rawValue === undefined) continue
      attrMap.set(attrName, rawValue)
    }
  }

  const attrs = Array.from(attrMap.entries(), ([name, val]) => `${name}="${escapeAttr(val)}"`)
  let transformed = html.replace(/<html\b[^>]*>/i, `<html ${attrs.join(' ')}>`)

  if (options.nonce) {
    const escapedNonce = escapeAttr(options.nonce)
    transformed = transformed.replace(
      /<script\b(?![^>]+\bnonce=)/gi,
      `<script nonce="${escapedNonce}"`,
    )
  }

  const basePath = attrMap.get('data-base-path')
  if (typeof basePath === 'string' && basePath) {
    transformed = transformed.replace(
      'href="/favicon.ico"',
      `href="${escapeAttr(basePath)}/favicon.ico"`,
    )
  }

  return transformed
}
