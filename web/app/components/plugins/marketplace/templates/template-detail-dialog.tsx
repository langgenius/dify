import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import { useLocale, useTranslation } from '#i18n'
import { marketplaceLinks } from '@/features/marketplace/links'
import { useResolvedTheme } from '@/features/theme/hooks'
import { MarketplaceDetailDialogSurface, MarketplaceDetailFrame } from '../detail-dialog/frame'

const MARKETPLACE_INSTALL_MESSAGE_TYPE = 'dify-marketplace:install-template'

const isInstallRequest = (data: unknown, templateId: string) =>
  typeof data === 'object' &&
  data !== null &&
  'type' in data &&
  'templateId' in data &&
  data.type === MARKETPLACE_INSTALL_MESSAGE_TYPE &&
  data.templateId === templateId

export function TemplateDetailDialogContent({
  template,
  onInstall,
}: {
  template: MarketplaceTemplate
  onInstall: () => void
}) {
  const { t } = useTranslation(['plugin'])
  const locale = useLocale()
  const theme = useResolvedTheme()
  const detailLabel = t(($) => $['detailPanel.operation.detail'], { ns: 'plugin' })

  return (
    <MarketplaceDetailDialogSurface>
      <MarketplaceDetailFrame
        key={template.id}
        src={marketplaceLinks.template(template, {
          language: locale,
          source: globalThis.location?.origin,
          theme,
          view: 'modal',
        })}
        title={`${template.template_name} · ${detailLabel}`}
        onMessage={(data) => {
          if (isInstallRequest(data, template.id)) onInstall()
        }}
      />
    </MarketplaceDetailDialogSurface>
  )
}
