import type { RequestErrorTranslator } from './request-error-message'
import { getI18n } from 'react-i18next'

/** The request error translations for code outside React, or `undefined` until they are loaded. */
export function getRequestErrorTranslator(): RequestErrorTranslator | undefined {
  const i18n = getI18n()
  // A failed resource load still resolves `loadNamespaces` and can mark the namespace loaded, so
  // the bundle itself decides whether translations exist.
  return i18n?.getResourceBundle(i18n.resolvedLanguage ?? i18n.language, 'requestErrors')
    ? i18n.getFixedT(null, 'requestErrors')
    : undefined
}
