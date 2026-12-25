import type { InitOptions } from 'i18next'
import type { Namespace } from './resources'
import { defaultNS, namespaces } from './resources'

export function getInitOptions(requiredNamespaces: readonly Namespace[] = namespaces): InitOptions {
  return {
    load: 'currentOnly',
    // The build fills untranslated messages with English, so no page downloads English as well.
    fallbackLng: false,
    // Empty translations intentionally hide optional labels and sentence fragments.
    returnEmptyString: true,
    partialBundledLanguages: true,
    defaultNS,
    enableSelector: 'optimize',
    keySeparator: false,
    ns: [...requiredNamespaces],
    interpolation: {
      escapeValue: false,
    },
  }
}
