import { getApplicationTitle } from '@/utils/document-title'
import { basePath } from '@/utils/var'

export function resolveRootBranding(systemFeatures: {
  branding?: {
    enabled: boolean
    application_title?: string
    favicon?: string
  }
}) {
  const defaultFavicon = `${basePath}/favicon.ico`

  const branding = systemFeatures.branding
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
    applicationTitle,
    icons: brandedFavicon
      ? { icon: brandedFavicon, apple: brandedFavicon }
      : { icon: defaultFavicon },
  }
}
