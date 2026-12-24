import type { MarketplaceTemplate } from '@dify/contracts/marketplace'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useRef } from 'react'
import AppIcon from '@/app/components/base/app-icon'
import Partner from '@/app/components/plugins/base/badges/partner'
import {
  getMarketplacePluginIconUrl,
  getMarketplaceTemplateIconUrl,
} from '@/features/marketplace/api'
import { useRouter } from '@/next/navigation'
import { formatNumberAbbreviated } from '@/utils/format'
import DependencyIcons from '../dependency-icons'
import { useMarketplaceDetailNavigation } from '../use-detail-navigation'
import { TemplateDetailDialogContent } from './template-detail-dialog'
import { useOptionalTemplateDetailRoute } from './use-optional-template-detail-route'

type TemplateCardProps = {
  template: MarketplaceTemplate
  className?: string
  partnerText: string
}

export default function TemplateCard({ template, className, partnerText }: TemplateCardProps) {
  const router = useRouter()
  const navigation = useMarketplaceDetailNavigation()
  const externalHref = navigation.templateHref(template)
  const templateDetailRoute = useOptionalTemplateDetailRoute()
  const detailActionsRef = useRef<DialogActions>(null)
  const publisher =
    template.publisher_handle || template.publisher_unique_handle || template.creator_email || ''
  const dependencies = template.deps_plugins ?? []
  const imageUrl = template.icon_file_key ? getMarketplaceTemplateIconUrl(template.id) : undefined

  return (
    <article
      className={cn(
        'relative flex h-full flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pb-3 shadow-xs hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-md',
        className,
      )}
    >
      {externalHref ? (
        <a
          href={externalHref}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={template.template_name}
          className="absolute inset-0 rounded-xl outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        />
      ) : templateDetailRoute ? (
        <button
          type="button"
          aria-label={template.template_name}
          className="absolute inset-0 rounded-xl outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={() => templateDetailRoute.open(template)}
        />
      ) : (
        <Dialog actionsRef={detailActionsRef}>
          <DialogTrigger
            aria-label={template.template_name}
            className="absolute inset-0 rounded-xl"
          />
          <TemplateDetailDialogContent
            template={template}
            onInstall={() => {
              detailActionsRef.current?.close()
              router.push(`/apps?template-id=${encodeURIComponent(template.id)}`)
            }}
          />
        </Dialog>
      )}
      <div className="pointer-events-none flex shrink-0 items-center gap-3 px-4 pt-4 pb-2">
        <AppIcon
          size="large"
          icon={{
            icon_type: imageUrl ? 'image' : 'emoji',
            icon: template.icon || '📄',
            icon_url: imageUrl,
            icon_background: template.icon_background,
          }}
        />
        <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5">
          <div className="flex items-center">
            <span className="truncate text-start system-md-medium text-text-primary">
              {template.template_name}
            </span>
            {template.badges?.includes('partner') && (
              <Partner
                className="pointer-events-auto relative ms-0.5 size-4 shrink-0"
                text={partnerText}
              />
            )}
          </div>
          <div className="flex items-center gap-2 system-xs-regular text-text-tertiary">
            {publisher && (
              <span className="truncate" title={publisher}>
                {publisher}
              </span>
            )}
            {publisher && <span>·</span>}
            <span>{formatNumberAbbreviated(template.usage_count)}</span>
          </div>
        </div>
      </div>
      <div className="min-h-8 px-4 pt-1 pb-2 system-xs-regular text-text-secondary">
        <p className="line-clamp-2" title={template.overview}>
          {template.overview}
        </p>
      </div>
      <div className="pointer-events-none mt-auto">
        <DependencyIcons
          icons={dependencies.map((id) => ({ id, src: getMarketplacePluginIconUrl(id) }))}
          total={dependencies.length}
        />
      </div>
    </article>
  )
}
