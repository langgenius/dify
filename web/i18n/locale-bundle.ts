import type { i18n as I18nInstance } from 'i18next'
import type { Locale } from './locale'
import loaders from 'virtual:i18n-locale-bundles'

const bundledInstances = new WeakSet<I18nInstance>()

/**
 * Loads every namespace of `locale` at once. Afterwards no component of that instance suspends for
 * translations, so content that is already on screen is never hidden by a late namespace.
 */
export async function loadLocaleBundle(i18n: I18nInstance, locale: Locale) {
  bundledInstances.add(i18n)
  const { default: bundle } = await loaders[locale]()
  for (const [namespace, messages] of Object.entries(bundle))
    i18n.addResourceBundle(locale, namespace, messages, true, true)
  // The bundle already holds English for untranslated messages, so do not download English as well.
  i18n.options.fallbackLng = false
}

/** Whether `i18n` switches languages with whole bundles instead of single namespaces. */
export const usesLocaleBundles = (i18n: I18nInstance) => bundledInstances.has(i18n)
