import type { Namespace, NamespaceInFileName } from './resources'
import { kebabCase } from 'es-toolkit/string'
import { normalizeLocale } from './locale'
import { fetchNamespace } from './locale-files'

/** The `default` wrapper is what `i18next-resources-to-backend` unwraps. */
export const loadI18nResource = async (
  locale: string,
  namespace: Namespace | NamespaceInFileName,
) => ({
  default: await fetchNamespace(
    normalizeLocale(locale),
    kebabCase(namespace) as NamespaceInFileName,
  ),
})
