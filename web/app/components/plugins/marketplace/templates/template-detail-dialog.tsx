'use client'

import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { DialogProps } from '@langgenius/dify-ui/dialog'
import { useCallback } from 'react'
import { useLocale, useTranslation } from '#i18n'
import { marketplaceLinks } from '@/features/marketplace/links'
import { useResolvedTheme } from '@/features/theme/hooks'
import MarketplaceDetailDialogFrame from '../detail-dialog/frame'

const MARKETPLACE_INSTALL_MESSAGE_TYPE = 'dify-marketplace:install-template'

type TemplateDetailDialogProps = Required<Pick<DialogProps, 'open' | 'onOpenChange'>> & {
  template: MarketplaceTemplate
  onInstall: () => void
}

export default function TemplateDetailDialog({
  open,
  template,
  onInstall,
  onOpenChange,
}: TemplateDetailDialogProps) {
  const { t } = useTranslation(['plugin'])
  const locale = useLocale()
  const theme = useResolvedTheme()
  const detailLabel = t(($) => $['detailPanel.operation.detail'], { ns: 'plugin' })
  const detailURL = marketplaceLinks.template(template, {
    language: locale,
    source: globalThis.location?.origin,
    theme,
    view: 'modal',
  })
  const handleMessage = useCallback(
    (data: unknown) => {
      if (
        typeof data !== 'object' ||
        data === null ||
        !('type' in data) ||
        !('templateId' in data) ||
        data.type !== MARKETPLACE_INSTALL_MESSAGE_TYPE ||
        data.templateId !== template.id
      )
        return

      onInstall()
    },
    [onInstall, template.id],
  )

  return (
    <MarketplaceDetailDialogFrame
      open={open}
      src={detailURL}
      title={`${template.template_name} · ${detailLabel}`}
      onMessage={handleMessage}
      onOpenChange={onOpenChange}
    />
  )
}
