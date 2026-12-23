'use client'
import type { ReactNode } from 'react'
import type { PluginDetail } from '../types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useSuspenseQuery } from '@tanstack/react-query'
import { memo, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { getWorkspacePluginIconUrl } from '@/app/components/plugins/utils'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { useMarketplace } from '@/features/marketplace/client'
import { useResolvedTheme } from '@/features/theme/hooks'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { isEqualOrLaterThanVersion } from '@/utils/semver'
import Verified from '../base/badges/verified'
import Description from '../card/base/description'
import OrgInfo from '../card/base/org-info'
import Title from '../card/base/title'
import { usePluginPageContext } from '../plugin-page/context'
import { PluginSource } from '../types'
import Action from './action'

type PluginItemSummaryProps = {
  className?: string
  description: ReactNode
  icon: ReactNode
  title: ReactNode
}

function PluginItemSummary({ className, description, icon, title }: PluginItemSummaryProps) {
  return (
    <div
      className={cn(
        'relative rounded-[10px] border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-3',
        className,
      )}
    >
      <div className="flex">
        {icon}
        <div className="ms-3 w-0 grow">
          <div className="flex h-5 items-center">{title}</div>
          <div className="relative flex h-4 min-w-0 items-center">{description}</div>
        </div>
      </div>
    </div>
  )
}

export function PluginItemSkeleton() {
  return (
    <div className="flex min-w-[min(100%,496px)] flex-1 flex-col overflow-hidden rounded-xl bg-background-section-burn p-0.75">
      <PluginItemSummary
        icon={<Skeleton className="size-10 rounded-[10px]" />}
        title={<SkeletonText className="w-2/5 system-md-semibold" />}
        description={<SkeletonText className="w-4/5 system-xs-regular" />}
      />
      <div className="flex h-6.5 items-center justify-between gap-x-2 px-3 pt-1.5 pb-1">
        <SkeletonText className="w-28 system-xs-regular" />
        <SkeletonText className="w-24 system-2xs-medium-uppercase" />
      </div>
    </div>
  )
}

type Props = {
  canDeletePlugin?: boolean
  canUpdatePlugin?: boolean
  className?: string
  onDelete?: () => void
  plugin: PluginDetail
}

const PluginItem = ({
  canDeletePlugin = true,
  canUpdatePlugin = true,
  className,
  onDelete,
  plugin,
}: Props) => {
  const { t } = useTranslation(['plugin'])
  const theme = useResolvedTheme()
  const selectedPluginID = usePluginPageContext((v) =>
    v.selectedItem?.type === 'plugin' ? v.selectedItem.id : undefined,
  )
  const setSelectedItem = usePluginPageContext((v) => v.setSelectedItem)

  const {
    source,
    tenant_id,
    plugin_unique_identifier,
    meta,
    plugin_id,
    status,
    deprecated_reason,
  } = plugin
  const {
    category,
    author,
    name,
    label,
    description,
    icon,
    icon_dark,
    verified,
    meta: declarationMeta,
  } = plugin.declaration
  const endpointCount =
    plugin.declaration.endpoint?.endpoints?.filter((endpoint) => !endpoint.hidden).length ?? 0
  const hasEndpointDeclaration = !!plugin.declaration.endpoint

  const orgName = useMemo(() => {
    const sourcesWithAuthor: PluginSource[] = [PluginSource.github, PluginSource.marketplace]
    return sourcesWithAuthor.includes(source) ? author : ''
  }, [source, author])

  const { data: currentVersion } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.meta.currentVersion ?? '',
  })

  const isDifyVersionCompatible = useMemo(() => {
    if (!currentVersion) return true
    return isEqualOrLaterThanVersion(
      currentVersion,
      declarationMeta.minimum_dify_version ?? '0.0.0',
    )
  }, [currentVersion, declarationMeta.minimum_dify_version])

  const isDeprecated = useMemo(() => {
    return status === 'deleted' && !!deprecated_reason
  }, [status, deprecated_reason])

  const getValueFromI18nObject = useRenderI18nObject()
  const title = getValueFromI18nObject(label)
  const titleId = useId()
  const descriptionText = getValueFromI18nObject(description)
  const marketplace = useMarketplace()
  return (
    <div
      className={cn(
        'group/plugin-item relative flex min-w-[min(100%,496px)] flex-1 flex-col overflow-hidden rounded-xl p-0.75',
        selectedPluginID === plugin_id &&
          "after:pointer-events-none after:absolute after:inset-0 after:rounded-xl after:inset-ring-[1.5px] after:inset-ring-components-option-card-option-selected-border after:content-['']",
        source === PluginSource.debugging
          ? 'bg-[repeating-linear-gradient(-45deg,rgba(16,24,40,0.04),rgba(16,24,40,0.04)_5px,rgba(0,0,0,0.02)_5px,rgba(0,0,0,0.02)_10px)]'
          : 'bg-background-section-burn',
      )}
    >
      <button
        type="button"
        aria-labelledby={titleId}
        className="absolute inset-0 z-10 rounded-xl border-0 bg-transparent p-0 outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={() => setSelectedItem({ type: 'plugin', id: plugin.plugin_id })}
      />
      <PluginItemSummary
        className={className}
        icon={
          <PluginIdentityIcon
            size={40}
            src={getWorkspacePluginIconUrl(icon, tenant_id)}
            darkSrc={getWorkspacePluginIconUrl(icon_dark, tenant_id)}
            category={category}
          />
        }
        title={
          <>
            <div id={titleId} className="min-w-0">
              <Title title={title} />
            </div>
            {verified && (
              <Verified
                className="ms-0.5 size-4"
                text={t(($) => $['marketplace.verifiedTip'], { ns: 'plugin' })}
              />
            )}
            {!isDifyVersionCompatible && (
              <Popover>
                <PopoverTrigger
                  openOnHover
                  aria-label={t(($) => $.difyVersionNotCompatible, {
                    ns: 'plugin',
                    minimalDifyVersion: declarationMeta.minimum_dify_version ?? '0.0.0',
                  })}
                  className="relative z-20 ms-0.5 inline-flex size-4 shrink-0 border-0 bg-transparent p-0"
                >
                  <span
                    aria-hidden="true"
                    className="i-ri-error-warning-line size-4 text-text-destructive"
                  />
                </PopoverTrigger>
                <PopoverContent className="px-3 py-2 system-xs-regular text-text-tertiary">
                  {t(($) => $.difyVersionNotCompatible, {
                    ns: 'plugin',
                    minimalDifyVersion: declarationMeta.minimum_dify_version ?? '0.0.0',
                  })}
                </PopoverContent>
              </Popover>
            )}
            <span className="relative ms-1 inline-flex shrink-0">
              <Badge>
                {source === PluginSource.github ? plugin.meta!.version : plugin.version}
              </Badge>
              {source === PluginSource.marketplace &&
                !!plugin.latest_version &&
                plugin.latest_version !== plugin.version && (
                  <StatusDot status="error" size="sm" className="absolute -inset-e-0.5 -top-0.5" />
                )}
            </span>
          </>
        }
        description={
          <>
            <Description
              className="min-w-0 flex-1"
              text={descriptionText}
              descriptionLineRows={1}
            />
            <div className="pointer-events-none absolute inset-e-0 z-20 shrink-0 opacity-0 transition-opacity group-focus-within/plugin-item:pointer-events-auto group-focus-within/plugin-item:relative group-focus-within/plugin-item:opacity-100 group-hover/plugin-item:pointer-events-auto group-hover/plugin-item:relative group-hover/plugin-item:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:relative [@media(hover:none)]:opacity-100">
              <Action
                pluginUniqueIdentifier={plugin_unique_identifier}
                author={author}
                pluginName={name}
                isShowFetchNewVersion={canUpdatePlugin && source === PluginSource.github}
                isShowInfo={source === PluginSource.github}
                isShowDelete={canDeletePlugin}
                meta={meta}
                onDelete={onDelete}
                category={category}
              />
            </div>
          </>
        }
      />
      <div className="flex h-6.5 items-center gap-x-2 px-3 pt-1.5 pb-1">
        {/* Organization & Name */}
        <div className="flex grow items-center overflow-hidden">
          <OrgInfo
            orgName={orgName}
            packageName={name}
            packageNameClassName="w-auto max-w-[150px]"
          />
          {hasEndpointDeclaration && (
            <>
              <div className="mx-2 system-xs-regular text-text-quaternary">·</div>
              <div className="flex items-center gap-x-1 overflow-hidden system-xs-regular text-text-tertiary">
                <span aria-hidden="true" className="i-ri-login-circle-line size-3 shrink-0" />
                <span
                  className="truncate"
                  title={t(($) => $.endpointsEnabled, { ns: 'plugin', num: endpointCount })}
                >
                  {t(($) => $.endpointsEnabled, { ns: 'plugin', num: endpointCount })}
                </span>
              </div>
            </>
          )}
        </div>
        {/* Source */}
        <div className="flex shrink-0 items-center">
          {source === PluginSource.github && (
            <a
              href={`https://github.com/${meta!.repo}`}
              target="_blank"
              className="relative z-20 flex items-center gap-1"
            >
              <div className="system-2xs-medium-uppercase text-text-tertiary">
                {t(($) => $.from, { ns: 'plugin' })}
              </div>
              <div className="flex items-center space-x-0.5 text-text-secondary">
                <span aria-hidden className="i-custom-public-common-github size-3" />
                <div className="system-2xs-semibold-uppercase">GitHub</div>
                <span aria-hidden="true" className="i-ri-arrow-right-up-line size-3" />
              </div>
            </a>
          )}
          {source === PluginSource.marketplace && marketplace && (
            <a
              href={marketplace.plugin({ org: author, name }, { theme })}
              target="_blank"
              className="relative z-20 flex items-center gap-0.5"
            >
              <div className="system-2xs-medium-uppercase text-text-tertiary">
                {t(($) => $.from, { ns: 'plugin' })}{' '}
                <span className="text-text-secondary">marketplace</span>
              </div>
              <span
                aria-hidden="true"
                className="i-ri-arrow-right-up-line size-3 text-text-secondary"
              />
            </a>
          )}
          {source === PluginSource.local && (
            <div className="flex items-center gap-1">
              <span
                aria-hidden="true"
                className="i-ri-hard-drive-3-line size-3 text-text-tertiary"
              />
              <div className="system-2xs-medium-uppercase text-text-tertiary">Local Plugin</div>
            </div>
          )}
          {source === PluginSource.debugging && (
            <div className="flex items-center gap-1">
              <span aria-hidden="true" className="i-ri-bug-line size-3 text-text-warning" />
              <div className="system-2xs-medium-uppercase text-text-warning">Debugging Plugin</div>
            </div>
          )}
        </div>
        {/* Deprecated */}
        {source === PluginSource.marketplace && marketplace && isDeprecated && (
          <div className="flex shrink-0 items-center gap-x-2 system-2xs-medium-uppercase">
            <span className="text-text-tertiary">·</span>
            <span className="text-text-warning">{t(($) => $.deprecated, { ns: 'plugin' })}</span>
          </div>
        )}
      </div>
      {/* BG Effect for Deprecated Plugin */}
      {source === PluginSource.marketplace && marketplace && isDeprecated && (
        <div className="absolute -inset-e-11.25 -bottom-17.75 z-0 size-40 bg-components-badge-status-light-warning-halo opacity-60 blur-[120px]" />
      )}
    </div>
  )
}

export default memo(PluginItem)
