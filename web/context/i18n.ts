import type { DeploymentEdition } from '@dify/contracts/api/console/system-features/types.gen'
import type { Locale } from '@/i18n/locale'
import type { DocLanguage, DocPathWithoutLang, DocsProduct } from '@/types/doc-paths'
import { useAtomValue } from 'jotai'
import { useCallback } from 'react'
import { useLocale } from '#i18n'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { getDocLanguage } from '@/i18n/language'
import { getPluginLanguage } from '@/i18n/metadata'
import { docPathProductAvailability, isProductlessDocPath } from '@/types/doc-paths'

export const useGetLanguage = () => {
  const locale = useLocale()

  return getPluginLanguage(locale)
}

export const defaultDocBaseUrl = 'https://docs.dify.ai'
export const enterpriseDocBaseUrl = 'https://enterprise-docs.dify.ai'
export type DocPathMap = Partial<Record<Locale, DocPathWithoutLang>>

const getDocHomePath = () => '/home'

const getCurrentDocsProduct = (deploymentEdition: DeploymentEdition): DocsProduct => {
  if (deploymentEdition === 'CLOUD') return 'cloud'
  return 'self-host'
}

const splitPathHash = (path: string) => {
  const hashIndex = path.indexOf('#')
  if (hashIndex === -1) {
    return {
      pathname: path,
      hash: '',
    }
  }

  return {
    pathname: path.slice(0, hashIndex),
    hash: path.slice(hashIndex),
  }
}

const getProductAwarePath = (path: string, currentProduct: DocsProduct): string => {
  const { pathname, hash } = splitPathHash(path)
  if (!isProductlessDocPath(pathname)) return path

  const availableProducts: readonly DocsProduct[] = docPathProductAvailability[pathname]

  const targetProduct = availableProducts.includes(currentProduct)
    ? currentProduct
    : availableProducts[0]

  if (!targetProduct) return path

  return `/${targetProduct}${pathname}${hash}`
}

const replacePathPrefix = (path: string, sourcePrefix: string, targetPrefix: string): string => {
  if (path === sourcePrefix) return targetPrefix
  if (!path.startsWith(`${sourcePrefix}/`)) return path

  return `${targetPrefix}${path.slice(sourcePrefix.length)}`
}

const enterpriseDocPathOverrides: Readonly<Record<string, string>> = {
  '/use-dify/getting-started/introduction': '/use/build/workflow-chatflow',
  '/use-dify/workspace/export-import-apps': '/use/workspace/app-management',
  '/cli/overview': '/develop/cli/introduction',
}

const unavailableEnterpriseDocPaths: ReadonlySet<string> = new Set([
  '/use/knowledge/knowledge-request-rate-limit',
  '/use/knowledge/knowledge-storage-limit',
  '/use/workspace/subscription-management',
])

const getEnterpriseDocPath = (path: string): string => {
  const { pathname, hash } = splitPathHash(path)
  let targetPath = pathname

  if (!targetPath) return '/'

  const overriddenPath = enterpriseDocPathOverrides[targetPath]
  if (overriddenPath) return `${overriddenPath}${hash}`

  targetPath = replacePathPrefix(targetPath, '/use-dify', '/use')
  targetPath = replacePathPrefix(targetPath, '/api-reference', '/develop/api')
  targetPath = replacePathPrefix(targetPath, '/develop-plugin', '/develop/plugins')
  targetPath = replacePathPrefix(targetPath, '/cli', '/develop/cli')

  if (unavailableEnterpriseDocPaths.has(targetPath)) return '/'

  return `${targetPath}${hash}`
}

export const getEnterpriseDocUrl = (path: string, docLanguage: DocLanguage): string => {
  const targetPath = path ? getEnterpriseDocPath(path) : '/'

  return `${enterpriseDocBaseUrl}/${docLanguage}${targetPath}`
}

export const useDocLink = (
  options?: string | { baseUrl?: string; product?: DocsProduct },
): ((path?: DocPathWithoutLang, pathMap?: DocPathMap) => string) => {
  const { baseUrl, product } = typeof options === 'string' ? { baseUrl: options } : (options ?? {})
  const locale = useLocale()
  const deploymentEdition = useAtomValue(deploymentEditionAtom)
  const docsProduct = product ?? getCurrentDocsProduct(deploymentEdition)
  const useEnterpriseDocs = deploymentEdition === 'ENTERPRISE' && !baseUrl && !product
  let baseDocUrl = baseUrl || (useEnterpriseDocs ? enterpriseDocBaseUrl : defaultDocBaseUrl)
  baseDocUrl = baseDocUrl.endsWith('/') ? baseDocUrl.slice(0, -1) : baseDocUrl
  return useCallback(
    (path?: DocPathWithoutLang, pathMap?: DocPathMap): string => {
      const docLanguage = getDocLanguage(locale)
      const pathUrl = path || ''
      let targetPath = pathMap ? pathMap[locale] || pathUrl : pathUrl

      if (useEnterpriseDocs) return getEnterpriseDocUrl(targetPath, docLanguage)

      const languagePrefix = `/${docLanguage}`

      if (!targetPath) {
        targetPath = getDocHomePath()
      } else {
        targetPath = getProductAwarePath(targetPath, docsProduct)
      }

      return `${baseDocUrl}${languagePrefix}${targetPath}`
    },
    [baseDocUrl, docsProduct, locale, useEnterpriseDocs],
  )
}
