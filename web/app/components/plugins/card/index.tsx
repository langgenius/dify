'use client'
import type { ReactNode } from 'react'
import type { Plugin } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useAtomValue } from 'jotai'
import { memo } from 'react'
import { useTranslation } from '#i18n'
import { useGetLanguage } from '@/context/i18n'
import { currentWorkspaceIdAtom } from '@/context/workspace-state'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import { renderI18nObject } from '@/i18n/metadata'
import { formatNumber } from '@/utils/format'
import Partner from '../base/badges/partner'
import Verified from '../base/badges/verified'
import Icon from '../card/base/card-icon'
import { useCategories } from '../hooks'
import { getDarkIconUrl } from '../marketplace/plugin-identity-icon/asset-url'
import { getPluginCardIconUrl } from '../utils'
import CornerMark from './base/corner-mark'
import Description from './base/description'
import CardFrame from './base/frame'
import OrgInfo from './base/org-info'
import Title from './base/title'

export type CardPayload = Omit<Plugin, 'icon' | 'icon_dark'> & {
  icon: string | { content: string; background: string }
  icon_dark?: string | { content: string; background: string }
}

type Props = {
  className?: string
  payload: CardPayload
  titleLeft?: ReactNode
  installed?: boolean
  installFailed?: boolean
  hideCornerMark?: boolean
  descriptionLineRows?: number
  footer?: ReactNode
  limitedInstall?: boolean
  compact?: boolean
  variant?: 'default' | 'marketplace'
}

type CardIconProps = {
  icon: CardPayload['icon']
  installFailed?: boolean
  installed?: boolean
  darkIcon?: CardPayload['icon_dark']
  marketplace?: boolean
  plugin: Pick<Plugin, 'category' | 'from' | 'name' | 'org' | 'type'>
}

const WorkspaceCardIcon = ({ icon, darkIcon, installFailed, installed, plugin }: CardIconProps) => {
  const currentWorkspaceId = useAtomValue(currentWorkspaceIdAtom)
  const iconSrc = getPluginCardIconUrl(plugin, icon, currentWorkspaceId)

  return (
    <Icon
      src={iconSrc}
      darkSrc={getPluginCardIconUrl(plugin, darkIcon, currentWorkspaceId)}
      category={plugin.type === 'bundle' ? 'bundle' : plugin.category}
      installed={installed}
      installFailed={installFailed}
    />
  )
}

const CardIcon = ({
  icon,
  darkIcon,
  installFailed,
  installed,
  marketplace,
  plugin,
}: CardIconProps) => {
  if (marketplace || plugin.from === 'marketplace') {
    const iconSrc = getPluginCardIconUrl({ ...plugin, from: 'marketplace' }, icon, '')
    const iconUrl = getMarketplacePluginIconUrl(`${plugin.org}/${plugin.name}`, plugin.type)
    return (
      <Icon
        src={iconSrc}
        installed={installed}
        installFailed={installFailed}
        category={plugin.type === 'bundle' ? 'bundle' : plugin.category}
        darkSrc={typeof darkIcon === 'string' ? getDarkIconUrl(iconUrl, darkIcon) : darkIcon}
      />
    )
  }

  return (
    <WorkspaceCardIcon
      icon={icon}
      darkIcon={darkIcon}
      installFailed={installFailed}
      installed={installed}
      plugin={plugin}
    />
  )
}

const Card = ({
  className,
  payload,
  titleLeft,
  installed,
  installFailed,
  hideCornerMark,
  descriptionLineRows,
  footer,
  limitedInstall = false,
  compact = false,
  variant = 'default',
}: Props) => {
  const locale = useGetLanguage()
  const { t } = useTranslation(['plugin'])
  const { categoriesMap } = useCategories(true)
  const { category, type, name, org, label, brief, icon, icon_dark, verified, from } = payload
  const badges = payload.badges ?? []
  const pluginIdentity = { category, from, name, org, type }
  const getLocalizedText = (obj: Record<string, string> | undefined) =>
    obj ? renderI18nObject(obj, locale) : ''
  const isPartner = badges.includes('partner')
  const effectiveDescriptionLineRows = descriptionLineRows ?? (compact ? 1 : 2)
  const isMarketplaceVariant = variant === 'marketplace'
  const cornerMarkText = categoriesMap[type === 'bundle' ? type : category]?.label ?? ''

  if (isMarketplaceVariant) {
    return (
      <CardFrame
        className={cn(
          'h-37 transition-all group-hover:bg-components-panel-on-panel-item-bg-hover group-hover:shadow-md',
          className,
        )}
      >
        <div className="relative flex h-full flex-col">
          {!hideCornerMark && <CornerMark text={cornerMarkText} />}
          <div className="flex items-center gap-3 px-4 pt-4 pb-2">
            <CardIcon
              icon={icon}
              darkIcon={icon_dark}
              installed={installed}
              installFailed={installFailed}
              marketplace
              plugin={pluginIdentity}
            />
            <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5">
              <div className="flex h-5 min-w-0 items-center">
                <div className="truncate system-md-medium text-text-primary">
                  {getLocalizedText(label)}
                </div>
                {isPartner && (
                  <Partner
                    className="ms-0.5 size-4"
                    text={t(($) => $['marketplace.partnerTip'], { ns: 'plugin' })}
                  />
                )}
                {verified && (
                  <Verified
                    className="ms-0.5 size-4"
                    text={t(($) => $['marketplace.verifiedTip'], { ns: 'plugin' })}
                  />
                )}
                {titleLeft}
              </div>
              <div className="flex h-4 min-w-0 items-center gap-2 system-xs-regular text-text-tertiary">
                {org && (
                  <div className="flex min-w-0 items-center gap-1">
                    <span className="shrink-0 lowercase">
                      {t(($) => $['marketplace.by'], { ns: 'plugin' })}
                    </span>
                    <span className="truncate">{org}</span>
                  </div>
                )}
                {org && payload.install_count !== undefined && (
                  <span className="shrink-0 text-text-quaternary">·</span>
                )}
                {payload.install_count !== undefined && (
                  <span className="shrink-0">
                    {t(($) => $.install, {
                      ns: 'plugin',
                      num: formatNumber(payload.install_count),
                    })}
                  </span>
                )}
              </div>
            </div>
          </div>
          <Description
            className="mx-4 mt-1 text-text-secondary"
            text={getLocalizedText(brief)}
            descriptionLineRows={effectiveDescriptionLineRows}
          />
          {!!footer && <div className="px-4 pe-5 pt-2">{footer}</div>}
        </div>
      </CardFrame>
    )
  }

  return (
    <CardFrame className={className}>
      <div className={cn(compact ? 'p-3 pb-2' : 'p-4 pb-3', limitedInstall && 'pb-1')}>
        {!hideCornerMark && <CornerMark text={cornerMarkText} />}
        {/* Header */}
        <div className="flex">
          <CardIcon
            icon={icon}
            darkIcon={icon_dark}
            installed={installed}
            installFailed={installFailed}
            plugin={pluginIdentity}
          />
          <div className="ms-3 w-0 grow">
            <div className="flex h-5 items-center">
              <Title title={getLocalizedText(label)} />
              {isPartner && (
                <Partner
                  className="ms-0.5 size-4"
                  text={t(($) => $['marketplace.partnerTip'], { ns: 'plugin' })}
                />
              )}
              {verified && (
                <Verified
                  className="ms-0.5 size-4"
                  text={t(($) => $['marketplace.verifiedTip'], { ns: 'plugin' })}
                />
              )}
              {titleLeft} {/* This can be version badge */}
            </div>
            <OrgInfo className="mt-0.5" orgName={org} packageName={name} />
          </div>
        </div>
        <Description
          className={compact ? 'mt-1' : 'mt-3'}
          text={getLocalizedText(brief)}
          descriptionLineRows={effectiveDescriptionLineRows}
        />
        {!!footer && <div>{footer}</div>}
      </div>
      {limitedInstall && (
        <div className="relative flex h-8 items-center gap-x-2 px-3 after:absolute after:inset-0 after:bg-toast-warning-bg after:opacity-40">
          <span
            aria-hidden
            className="i-ri-alert-fill size-3 shrink-0 text-text-warning-secondary"
          />
          <p className="z-10 grow system-xs-regular text-text-secondary">
            {t(($) => $['installModal.installWarning'], { ns: 'plugin' })}
          </p>
        </div>
      )}
    </CardFrame>
  )
}

export function MarketplaceCardSkeleton() {
  return (
    <CardFrame className="h-37">
      <div className="flex items-center gap-3 px-4 pt-4 pb-2">
        <Skeleton className="size-10 rounded-[10px]" />
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <SkeletonText className="w-3/5 system-md-medium" />
          <SkeletonText className="w-2/5 system-xs-regular" />
        </div>
      </div>
      <div className="mx-4 mt-1">
        <SkeletonText className="w-full system-xs-regular" />
        <SkeletonText className="w-4/5 system-xs-regular" />
      </div>
    </CardFrame>
  )
}

export default memo(Card)
