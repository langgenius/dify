import type { BrandingModel } from '@dify/contracts/api/console/system-features/types.gen'

const DEFAULT_APPLICATION_TITLE = 'Dify'

export const getApplicationTitle = (
  branding?: Pick<BrandingModel, 'application_title' | 'enabled'>,
) =>
  branding?.enabled && branding.application_title
    ? branding.application_title
    : DEFAULT_APPLICATION_TITLE

export const formatDocumentTitle = (title: string, applicationTitle: string) =>
  title ? `${title} - ${applicationTitle}` : applicationTitle

let activeClientDocumentTitleCount = 0

export const registerActiveClientDocumentTitle = () => {
  activeClientDocumentTitleCount += 1
  let active = true
  return () => {
    if (!active) return
    active = false
    activeClientDocumentTitleCount = Math.max(0, activeClientDocumentTitleCount - 1)
  }
}

export const hasActiveClientDocumentTitle = () => activeClientDocumentTitleCount > 0
