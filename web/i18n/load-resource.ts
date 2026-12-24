import type { ResourceKey } from 'i18next'
import type { Namespace, NamespaceInFileName } from './resources'
import { kebabCase } from 'es-toolkit/string'
import { defaultLocale, normalizeLocale } from './locale'
import { partialNamespaceLocales } from './partial-namespaces'

type LocaleResourceModule = {
  loadResource: (fileNamespace: string) => Promise<{ default: ResourceKey }>
}

const loadLocaleResources = (locale: string): Promise<LocaleResourceModule> => {
  const normalized = normalizeLocale(locale)
  return import(`./locale-resources/${normalized}.ts`)
}

export const loadI18nResource = async (
  locale: string,
  namespace: Namespace | NamespaceInFileName,
) => {
  const normalizedLocale = normalizeLocale(locale)
  const fileNamespace = kebabCase(namespace)
  const resourceLocale =
    (partialNamespaceLocales[fileNamespace]?.includes(normalizedLocale) ?? true)
      ? normalizedLocale
      : defaultLocale
  const { loadResource } = await loadLocaleResources(resourceLocale)
  return loadResource(fileNamespace)
}
