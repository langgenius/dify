import type { Locale } from './locale'
import type { Namespace, NamespaceInFileName } from './resources'
import urlPrefixes, { availableFileNamespaces } from 'virtual:i18n-locale-files'

export type Messages = Record<string, string>

async function fetchJson<T>(url: string): Promise<T> {
  // The web server preloads bundles with the same credentials and mode as a plain `fetch`.
  // oxlint-disable-next-line no-restricted-globals -- Reads a static file of this build, not an API.
  const response = await fetch(url)
  if (!response.ok) throw new Error(`Failed to load translations: ${response.status} ${url}`)
  return response.json()
}

/** Every namespace of `locale`. */
export const fetchLocaleBundle = (locale: Locale) =>
  fetchJson<Record<Namespace, Messages>>(`${urlPrefixes[locale]}.json`)

/** A single namespace of `locale`. Returns `{}` if the namespace belongs to an extension excluded from this build. */
export const fetchNamespace = async (locale: Locale, fileNamespace: NamespaceInFileName) => {
  if (!availableFileNamespaces.has(fileNamespace)) return {}
  return fetchJson<Messages>(`${urlPrefixes[locale]}/${fileNamespace}.json`)
}
