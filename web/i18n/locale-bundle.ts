import type { i18n as I18nInstance } from 'i18next'
import type { Locale } from './locale'
import { fetchLocaleBundle } from './locale-files'

const bundledInstances = new WeakSet<I18nInstance>()
const bundles = new Map<Locale, ReturnType<typeof fetchLocaleBundle>>()

/** Several route loaders ask for the same bundle. A failed download is tried again. */
function getLocaleBundle(locale: Locale) {
  const pending = bundles.get(locale)
  if (pending) return pending
  const bundle = fetchLocaleBundle(locale)
  bundles.set(locale, bundle)
  bundle.catch(() => bundles.delete(locale))
  return bundle
}

/**
 * Loads every namespace of `locale` at once. Afterwards no component of that instance suspends for
 * translations, so content that is already on screen is never hidden by a late namespace.
 */
export async function loadLocaleBundle(i18n: I18nInstance, locale: Locale) {
  bundledInstances.add(i18n)
  const bundle = await getLocaleBundle(locale)
  for (const [namespace, messages] of Object.entries(bundle))
    i18n.addResourceBundle(locale, namespace, messages, true, true)
}

/** Whether `i18n` switches languages with whole bundles instead of single namespaces. */
export const usesLocaleBundles = (i18n: I18nInstance) => bundledInstances.has(i18n)
