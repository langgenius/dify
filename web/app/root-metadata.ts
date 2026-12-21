import type { Metadata } from '@/next'
import { getApplicationTitle } from '@/utils/document-title'
import { basePath } from '@/utils/var'

export function resolveRootMetadata(
  systemFeatures?: {
    branding?: {
      enabled: boolean
      application_title?: string
      favicon?: string
    }
  },
  isErrorDocument = false,
): Metadata {
  const defaultFavicon = `${basePath}/favicon.ico`
  if (isErrorDocument) return { icons: { icon: defaultFavicon } }

  const branding = systemFeatures?.branding
  const applicationTitle = getApplicationTitle(
    branding
      ? {
          enabled: branding.enabled,
          application_title: branding.application_title ?? '',
        }
      : undefined,
  )
  const brandedFavicon = branding?.enabled && branding.favicon ? branding.favicon : undefined

  return {
    title: {
      default: applicationTitle,
      template: `%s - ${applicationTitle}`,
    },
    icons: brandedFavicon
      ? { icon: brandedFavicon, apple: brandedFavicon }
      : { icon: defaultFavicon },
  }
}
