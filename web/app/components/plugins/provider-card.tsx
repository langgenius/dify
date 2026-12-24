import type { PluginListDialogPayload } from './marketplace/list/plugin-list-dialogs'
import type { Plugin } from './types'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { useResolvedTheme } from '@/features/theme/hooks'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import Icon from './card/base/card-icon'
import Description from './card/base/description'
import DownloadCount from './card/base/download-count'
import usePluginInstallPermission from './install-plugin/hooks/use-plugin-install-permission'
import { GRID_CLASS } from './marketplace/list/collection-constants'
import { getDarkIconUrl } from './marketplace/plugin-identity-icon/asset-url'
import { useMarketplaceDetailNavigation } from './marketplace/use-detail-navigation'

type Props = {
  className?: string
  marketplace: MarketplaceLinks
  payload: Plugin
}

/** Belongs in a marketplace `List`, which owns the dialog that its install button opens. */
const ProviderCardComponent = ({ className, marketplace, payload }: Props) => {
  const getValueFromI18nObject = useRenderI18nObject()
  const { t } = useTranslation(['plugin'])
  const theme = useResolvedTheme()
  const { canInstallPlugin } = usePluginInstallPermission()
  const { org, label } = payload
  const pluginLabel = getValueFromI18nObject(label)
  const titleId = useId()
  const locale = useLocale()
  const navigation = useMarketplaceDetailNavigation()

  // Memoize the marketplace link params to prevent unnecessary re-renders
  const marketplaceLinkParams = useMemo(() => ({ language: locale, theme }), [locale, theme])

  return (
    <article
      aria-labelledby={titleId}
      className={cn(
        'group relative rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-4 pb-3 shadow-xs hover:bg-components-panel-on-panel-item-bg',
        className,
      )}
    >
      {/* Header */}
      <div className="flex">
        <Icon
          src={payload.icon}
          darkSrc={
            typeof payload.icon_dark === 'string'
              ? getDarkIconUrl(payload.icon, payload.icon_dark)
              : undefined
          }
          category={payload.type === 'bundle' ? 'bundle' : payload.category}
        />
        <div className="ms-3 w-0 grow">
          <div className="flex h-5 items-center">
            <h2
              id={titleId}
              className="truncate system-md-semibold text-text-secondary"
              title={pluginLabel}
            >
              {pluginLabel}
            </h2>
            {/* <RiVerifiedBadgeLine className="shrink-0 ml-0.5 w-4 h-4 text-text-accent" /> */}
          </div>
          <div className="mb-1 flex h-4 items-center justify-between">
            <div className="flex items-center">
              <div className="system-xs-regular text-text-tertiary">{org}</div>
              <div className="mx-2 system-xs-regular text-text-quaternary">·</div>
              <DownloadCount downloadCount={payload.install_count || 0} />
            </div>
          </div>
        </div>
      </div>
      <Description
        className="mt-3"
        text={getValueFromI18nObject(payload.brief)}
        descriptionLineRows={2}
      ></Description>
      <div className="mt-3 flex space-x-0.5">
        {payload.tags.map((tag) => (
          <Badge key={tag.name}>{tag.name.toUpperCase()}</Badge>
        ))}
      </div>
      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center gap-2 rounded-xl bg-linear-to-tr from-components-panel-on-panel-item-bg to-background-gradient-mask-transparent p-4 pt-4 opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100">
        {canInstallPlugin && (
          <DialogTrigger<PluginListDialogPayload>
            payload={{ type: 'install', plugin: payload }}
            aria-label={`${t(($) => $['detailPanel.operation.install'], { ns: 'plugin' })} ${pluginLabel}`}
            render={<Button className="grow" variant="primary" />}
          >
            {t(($) => $['detailPanel.operation.install'], { ns: 'plugin' })}
          </DialogTrigger>
        )}
        <a
          aria-label={`${t(($) => $['detailPanel.operation.detail'], { ns: 'plugin' })} ${pluginLabel}`}
          href={
            navigation.pluginHref(payload) ?? marketplace.plugin(payload, marketplaceLinkParams)
          }
          target="_blank"
          rel="noopener noreferrer"
          className={cn(buttonVariants({ variant: 'secondary' }), 'grow gap-0.5')}
        >
          {t(($) => $['detailPanel.operation.detail'], { ns: 'plugin' })}
          <span className="i-ri-arrow-right-up-line size-4" />
        </a>
      </div>
    </article>
  )
}

type ProviderCardListSkeletonProps = {
  cardClassName: string
  cardContainerClassName: string
}

/** Takes the class names that the marketplace `List` and its cards are given. */
export function ProviderCardListSkeleton({
  cardClassName,
  cardContainerClassName,
}: ProviderCardListSkeletonProps) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className={cn(GRID_CLASS, cardContainerClassName)}
    >
      {Array.from({ length: 6 }, (_, index) => (
        <div
          key={index}
          className={cn(
            'rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-4 pb-3 shadow-xs',
            cardClassName,
          )}
        >
          <div className="flex">
            <Skeleton className="size-10 rounded-[10px]" />
            <div className="ms-3 w-0 grow">
              <SkeletonText className="w-3/5 system-md-semibold" />
              <SkeletonText className="w-2/5 system-xs-regular" />
            </div>
          </div>
          <div className="mt-3">
            <SkeletonText className="w-full system-xs-regular" />
            <SkeletonText className="w-4/5 system-xs-regular" />
          </div>
        </div>
      ))}
    </div>
  )
}

// Memoize the component to prevent unnecessary re-renders when props haven't changed
const ProviderCard = memo(ProviderCardComponent)

export default ProviderCard
