import type { RouteObject } from 'react-router'
import { getRootI18n } from '@/i18n/instance'
import { normalizeLocale } from '@/i18n/locale'
import { loadLocaleBundle } from '@/i18n/locale-bundle'
import { reportClientError } from '@/service/client-error'

/** Loads every translation next to the page code, so a page never hides itself for a late one. */
export const bundledTranslations: Pick<RouteObject, 'loader' | 'shouldRevalidate'> = {
  loader: async () => {
    const i18n = getRootI18n()
    try {
      await loadLocaleBundle(i18n, normalizeLocale(i18n.language))
    } catch (error) {
      // Components still load their own namespaces on demand.
      reportClientError(error)
    }
    return null
  },
  // The bundle stays loaded, and a language change loads its own.
  shouldRevalidate: () => false,
}
