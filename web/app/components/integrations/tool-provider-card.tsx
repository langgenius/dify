'use client'

import type { ComponentProps, ReactNode } from 'react'
import type { Collection } from '@/app/components/tools/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import Icon from '@/app/components/plugins/card/base/card-icon'
import CornerMark from '@/app/components/plugins/card/base/corner-mark'
import { CollectionType } from '@/app/components/tools/types'
import { useGetLanguage } from '@/context/i18n'
import { renderI18nObject } from '@/i18n/metadata'

const getCollectionPluginIdentity = (collection: Collection) => {
  const [org, ...nameParts] = collection.plugin_id?.split('/').filter(Boolean) ?? []

  if (org && nameParts.length) {
    return {
      org,
      name: nameParts.join('/'),
    }
  }

  return {
    org: collection.author || '',
    name: collection.name,
  }
}

type LabeledCardLayoutProps = ComponentProps<'div'> & {
  icon: ReactNode
  heading: ReactNode
  author: ReactNode
  description: ReactNode
  labels: ReactNode
}

function LabeledCardLayout({
  icon,
  heading,
  author,
  description,
  labels,
  className,
  ...props
}: LabeledCardLayoutProps) {
  return (
    <div
      {...props}
      className={cn(
        'relative flex min-w-0 flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pb-3 shadow-xs',
        className,
      )}
    >
      <div className="flex w-full shrink-0 items-center gap-3 px-4 pt-4 pb-2">
        {icon}
        <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
          {heading}
          {author}
        </div>
      </div>
      <div className="w-full px-4 pt-1 pb-2">{description}</div>
      <div className="flex h-6 w-full shrink-0 items-center px-4 py-1">{labels}</div>
    </div>
  )
}

/** Stands in for a card with `variant="labeled"`. */
export function LabeledToolProviderCardSkeleton() {
  return (
    <LabeledCardLayout
      icon={<Skeleton className="size-10 rounded-[10px]" />}
      heading={<SkeletonText className="w-2/5 system-md-semibold" />}
      author={<SkeletonText className="w-1/3 system-xs-regular" />}
      description={
        <>
          <SkeletonText className="w-full system-xs-regular" />
          <SkeletonText className="w-4/5 system-xs-regular" />
        </>
      }
      labels={<SkeletonText className="w-28 system-xs-regular" />}
    />
  )
}

type IntegrationsToolProviderCardProps = {
  collection: Collection
  current?: boolean
  showBuiltInBadge?: boolean
  variant?: 'default' | 'labeled'
}

function IntegrationsToolProviderCard({
  collection,
  current,
  showBuiltInBadge = false,
  variant = 'default',
}: IntegrationsToolProviderCardProps) {
  const language = useGetLanguage()
  const { t } = useTranslation(['dataset', 'tools'])
  const title = renderI18nObject(collection.label, language)
  const description = renderI18nObject(collection.description, language)
  const { org, name } = getCollectionPluginIdentity(collection)
  const toolsCount = collection.tools?.length ?? 0
  const builtInLabel = t(($) => $['metadata.datasetMetadata.builtIn'], { ns: 'dataset' })
  const shouldShowBuiltInBadge = showBuiltInBadge && !collection.plugin_id
  const isLabeledVariant = variant === 'labeled'

  if (isLabeledVariant) {
    return (
      <LabeledCardLayout
        data-testid={`card-${collection.name}`}
        data-from={collection.plugin_id ? 'marketplace' : 'package'}
        data-org={collection.plugin_id ? org : ''}
        className={cn(
          'group/tool-provider cursor-pointer hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-md',
          current &&
            "after:pointer-events-none after:absolute after:inset-0 after:rounded-xl after:inset-ring-[1.5px] after:inset-ring-components-option-card-option-selected-border after:content-['']",
        )}
        icon={
          <Icon
            src={collection.icon}
            darkSrc={collection.icon_dark}
            category={collection.type === CollectionType.mcp ? 'mcp' : 'tool'}
            size="large"
          />
        }
        heading={
          <div className="min-w-0 truncate system-md-semibold text-text-secondary" title={title}>
            {title}
          </div>
        }
        author={
          <div
            className="h-4 truncate system-xs-regular text-text-tertiary"
            title={
              collection.author
                ? `${t(($) => $.author, { ns: 'tools' })} ${collection.author}`
                : undefined
            }
          >
            {collection.author && `${t(($) => $.author, { ns: 'tools' })} ${collection.author}`}
          </div>
        }
        description={
          <div
            className="line-clamp-2 min-h-8 system-xs-regular text-text-tertiary"
            title={description}
          >
            {description}
          </div>
        }
        labels={
          <div className="flex h-4 min-w-0 flex-1 flex-wrap items-start gap-x-2 gap-y-1 overflow-hidden system-xs-regular whitespace-nowrap">
            {collection.labels?.map((label) => (
              <div key={label} className="flex max-w-30 shrink-0 items-center gap-0.5">
                <span className="text-text-quaternary">#</span>
                <span className="min-w-0 truncate text-text-tertiary" title={label}>
                  {label}
                </span>
              </div>
            ))}
          </div>
        }
      />
    )
  }

  return (
    <div
      data-testid={`card-${collection.name}`}
      data-from={collection.plugin_id ? 'marketplace' : 'package'}
      data-org={collection.plugin_id ? org : ''}
      className={cn(
        'group/tool-provider relative flex min-w-[min(100%,496px)] flex-1 cursor-pointer flex-col overflow-hidden rounded-xl bg-background-section-burn p-0.75',
        current &&
          "after:pointer-events-none after:absolute after:inset-0 after:rounded-xl after:inset-ring-[1.5px] after:inset-ring-components-option-card-option-selected-border after:content-['']",
      )}
    >
      <div className="relative flex w-full items-center gap-3 overflow-hidden rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-3 group-hover/tool-provider:bg-components-panel-on-panel-item-bg-hover">
        <Icon
          src={collection.icon}
          darkSrc={collection.icon_dark}
          category={collection.type === CollectionType.mcp ? 'mcp' : 'tool'}
          size="large"
        />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
          <div className="flex min-w-0 items-center gap-1">
            <div className="min-w-0 truncate system-md-semibold text-text-secondary" title={title}>
              {title}
            </div>
          </div>
          <div className="w-full truncate system-xs-regular text-text-tertiary" title={description}>
            {description}
          </div>
        </div>
      </div>
      <div className="flex h-6.5 w-full items-center gap-2 px-3 pt-1.5 pb-1">
        <div className="flex h-4 min-w-0 flex-1 items-center gap-0.5 system-xs-regular">
          {!!org && (
            <>
              <div className="min-w-0 shrink truncate text-text-tertiary" title={org}>
                {org}
              </div>
              <div className="shrink-0 text-text-quaternary">/</div>
            </>
          )}
          <div className="min-w-0 shrink truncate text-text-tertiary" title={name}>
            {name}
          </div>
        </div>
        {toolsCount > 0 && (
          <>
            <div className="shrink-0 system-xs-regular text-text-quaternary">·</div>
            <div className="flex shrink-0 items-center gap-1">
              <span
                aria-hidden="true"
                className="i-ri-login-circle-line size-3 shrink-0 text-text-tertiary"
              />
              <div className="system-xs-regular text-text-tertiary">
                {t(($) => $['mcp.toolsCount'], { ns: 'tools', count: toolsCount })}
              </div>
            </div>
          </>
        )}
      </div>
      {shouldShowBuiltInBadge && <CornerMark text={builtInLabel} />}
    </div>
  )
}

export default memo(IntegrationsToolProviderCard)
