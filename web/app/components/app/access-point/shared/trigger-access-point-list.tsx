'use client'

import type { ReactNode } from 'react'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch, SwitchSkeleton } from '@langgenius/dify-ui/switch'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AccessPointEmptyContent } from '@/app/components/base/access-point/card'
import { CopyFeedback } from '@/app/components/base/copy-feedback'
import { TextLink } from '@/app/components/base/text-link'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { useDocLink } from '@/context/i18n'
import { canFindTool } from '@/utils'

const WEBHOOK_URL_TAIL_LENGTH = 6

function stripUrlScheme(url: string) {
  return url.replace(/^https?:\/\//i, '')
}

function splitWebhookUrl(url: string) {
  if (url.length <= WEBHOOK_URL_TAIL_LENGTH) return { head: '', tail: url }
  return {
    head: url.slice(0, -WEBHOOK_URL_TAIL_LENGTH),
    tail: url.slice(-WEBHOOK_URL_TAIL_LENGTH),
  }
}

function TriggerIcon({
  triggerType,
  providerName,
  triggerPlugins,
}: {
  triggerType?: string
  providerName?: string
  triggerPlugins: TriggerWithProvider[]
}) {
  const blockType =
    triggerType === 'trigger-schedule'
      ? BlockEnum.TriggerSchedule
      : triggerType === 'trigger-plugin'
        ? BlockEnum.TriggerPlugin
        : BlockEnum.TriggerWebhook
  const pluginTrigger =
    triggerType === 'trigger-plugin' && providerName
      ? triggerPlugins.find(
          (candidate) =>
            canFindTool(candidate.id, providerName) ||
            candidate.id.includes(providerName) ||
            candidate.name === providerName,
        )
      : undefined

  return (
    <span className="shrink-0">
      <BlockIcon
        type={blockType}
        size="md"
        toolIcon={pluginTrigger?.icon}
        toolIconDark={pluginTrigger?.icon_dark}
      />
    </span>
  )
}

// One trigger of the Built-in and deployed environment Trigger cards; the caller owns the switch.
export function TriggerAccessPointRow({
  title,
  triggerType,
  providerName,
  webhookUrl,
  environmentName,
  enabled,
  paused = false,
  canManageAccessPoint,
  triggerPlugins,
  onEnabledChange,
}: {
  title?: string
  triggerType?: string
  providerName?: string
  webhookUrl?: string
  environmentName?: string
  enabled: boolean
  paused?: boolean
  canManageAccessPoint: boolean
  triggerPlugins: TriggerWithProvider[]
  onEnabledChange: (enabled: boolean) => void
}) {
  const { t } = useTranslation(['agentV2', 'appOverview', 'deployments'])
  const [expanded, setExpanded] = useState(false)
  const isPaused = enabled && paused
  const statusLabel = isPaused
    ? t(($) => $['studio.suspended'], {
        ns: 'deployments',
      })
    : enabled
      ? t(($) => $['agentDetail.access.status.inService'], {
          ns: 'agentV2',
        })
      : t(($) => $['overview.status.disable'], {
          ns: 'appOverview',
        })
  const showWebhookUrl = triggerType === 'trigger-webhook' && Boolean(webhookUrl)
  const inlineWebhookParts =
    showWebhookUrl && webhookUrl ? splitWebhookUrl(stripUrlScheme(webhookUrl)) : null
  const copyWebhookUrlLabel = t(($) => $['studio.accessPoint.copyWebhookUrl'], {
    ns: 'deployments',
  })
  const copiedWebhookUrlLabel = environmentName
    ? t(($) => $['studio.accessPoint.copiedWebhookUrlForEnvironment'], {
        ns: 'deployments',
        environment: environmentName,
      })
    : t(($) => $['studio.accessPoint.copiedWebhookUrl'], {
        ns: 'deployments',
      })

  const statusAndSwitch = (
    <div className="ms-auto flex shrink-0 items-center gap-2.5">
      <span
        className={cn(
          'flex shrink-0 items-center gap-1 system-xs-semibold-uppercase',
          isPaused
            ? 'text-util-colors-warning-warning-600'
            : enabled
              ? 'text-text-secondary'
              : 'text-text-tertiary',
        )}
      >
        <StatusDot size="sm" status={isPaused ? 'warning' : enabled ? 'success' : 'disabled'} />
        {statusLabel}
      </span>
      <Switch
        checked={enabled}
        disabled={!canManageAccessPoint}
        aria-label={title}
        onCheckedChange={(nextEnabled) => {
          if (canManageAccessPoint) onEnabledChange(nextEnabled)
        }}
      />
    </div>
  )

  if (showWebhookUrl && webhookUrl && inlineWebhookParts) {
    return (
      <Collapsible open={expanded} onOpenChange={setExpanded} className="group/row">
        <div
          className={cn(
            'flex min-h-8 items-center gap-2 px-2 py-1 transition-colors motion-reduce:transition-none',
            expanded
              ? 'rounded-t-lg rounded-b-[2px] bg-state-base-hover'
              : 'rounded-lg hover:bg-state-base-hover',
          )}
        >
          <CollapsibleTrigger
            aria-label={title}
            className="flex min-w-0 flex-1 cursor-pointer items-center gap-2 rounded-md text-start"
          >
            <span className="flex w-40 shrink-0 items-center gap-2">
              <TriggerIcon
                triggerType={triggerType}
                providerName={providerName}
                triggerPlugins={triggerPlugins}
              />
              <span className="flex min-w-0 items-center gap-0.5">
                <span className="min-w-0 truncate system-sm-medium text-text-secondary">
                  {title}
                </span>
                <span
                  aria-hidden="true"
                  className={cn(
                    'i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary transition-transform motion-reduce:transition-none',
                    expanded && 'rotate-90',
                  )}
                />
              </span>
            </span>
            {!expanded && (
              <span
                className="flex min-w-0 flex-1 items-center overflow-hidden system-xs-regular text-text-tertiary"
                translate="no"
              >
                {inlineWebhookParts.head && (
                  <span className="min-w-0 shrink truncate">{inlineWebhookParts.head}</span>
                )}
                <span className="shrink-0 whitespace-nowrap">{inlineWebhookParts.tail}</span>
              </span>
            )}
          </CollapsibleTrigger>
          {!expanded && (
            <div className="shrink-0 opacity-0 transition-opacity group-focus-within/row:opacity-100 group-hover/row:opacity-100 motion-reduce:transition-none [@media(hover:none)]:opacity-100">
              <CopyFeedback
                content={webhookUrl}
                render={(props) => <IconButton size="sm" {...props} />}
                className="hover:bg-state-base-hover-alt"
                copyLabel={copyWebhookUrlLabel}
                copiedLabel={copiedWebhookUrlLabel}
              />
            </div>
          )}
          {statusAndSwitch}
        </div>
        <CollapsiblePanel>
          <div className="mt-0.5 rounded-t-[2px] rounded-b-lg bg-state-base-hover py-2.5 ps-10 pe-3">
            <div className="flex items-center gap-1.5">
              <span className="system-xs-medium-uppercase text-text-secondary">
                {t(($) => $['studio.accessPoint.webhookUrl'], { ns: 'deployments' })}
              </span>
              {environmentName && (
                <>
                  <span aria-hidden="true" className="text-text-quaternary">
                    ·
                  </span>
                  <span className="truncate system-xs-regular text-text-secondary">
                    {environmentName}
                  </span>
                </>
              )}
            </div>
            <div className="mt-1 flex items-center gap-1.5">
              <span
                className="min-w-0 system-xs-regular break-all text-text-tertiary"
                translate="no"
              >
                {webhookUrl}
              </span>
              <CopyFeedback
                content={webhookUrl}
                render={(props) => <IconButton size="sm" {...props} />}
                className="shrink-0 hover:bg-state-base-hover-alt"
                copyLabel={copyWebhookUrlLabel}
                copiedLabel={copiedWebhookUrlLabel}
              />
            </div>
          </div>
        </CollapsiblePanel>
      </Collapsible>
    )
  }

  return (
    <div className="flex min-h-8 items-center gap-2 rounded-lg px-2 py-1 hover:bg-state-base-hover">
      {providerName ? (
        <>
          <span className="flex w-40 shrink-0 items-center gap-2">
            <TriggerIcon
              triggerType={triggerType}
              providerName={providerName}
              triggerPlugins={triggerPlugins}
            />
            <span className="min-w-0 truncate system-sm-medium text-text-secondary">{title}</span>
          </span>
          <span className="min-w-0 flex-1 truncate system-xs-regular text-text-tertiary">
            {providerName}
          </span>
        </>
      ) : (
        <span className="flex min-w-0 flex-1 items-center gap-2">
          <TriggerIcon
            triggerType={triggerType}
            providerName={providerName}
            triggerPlugins={triggerPlugins}
          />
          <span className="min-w-0 truncate system-sm-medium text-text-secondary">{title}</span>
        </span>
      )}
      {statusAndSwitch}
    </div>
  )
}

// The body of a Trigger card: loading, the empty explanation, or the enabled count and rows.
export function TriggerAccessPointList({
  loading,
  active,
  enabledCount,
  total,
  children,
}: {
  loading: boolean
  active: boolean
  enabledCount: number
  total: number
  children: ReactNode
}) {
  const { t } = useTranslation(['appOverview', 'deployments'])
  const docLink = useDocLink()

  return (
    <>
      {loading && (
        <div className="flex flex-col px-4 py-3">
          <div className="flex h-6 items-center">
            <SkeletonText className="w-24 system-xs-medium-uppercase" />
          </div>
          <div className="mt-1 flex flex-col gap-1">
            {Array.from({ length: 2 }, (_, index) => (
              <div key={index} className="flex min-h-11 items-center gap-3 rounded-lg px-2 py-1.5">
                <Skeleton className="size-6 rounded-lg" />
                <div className="w-28 shrink-0">
                  <SkeletonText className="w-20 system-sm-medium" />
                </div>
                <div className="min-w-0 flex-1">
                  <SkeletonText className="w-16 system-xs-regular" />
                </div>
                <SkeletonText className="w-16 shrink-0 system-xs-semibold-uppercase" />
                <SwitchSkeleton />
              </div>
            ))}
          </div>
        </div>
      )}
      {!loading && (!active || total === 0) && (
        <AccessPointEmptyContent>
          <span>
            {t(($) => $['overview.triggerInfo.triggerStatusDescription'], {
              ns: 'appOverview',
            })}{' '}
            <TextLink href={docLink('/use-dify/nodes/trigger/overview')} target="_blank">
              {t(($) => $['overview.triggerInfo.learnAboutTriggers'], {
                ns: 'appOverview',
              })}
            </TextLink>
          </span>
        </AccessPointEmptyContent>
      )}
      {active && total > 0 && (
        <div className="flex flex-col px-4 py-3">
          <div className="flex h-6 items-center system-xs-medium-uppercase text-text-secondary">
            {t(($) => $['studio.accessPoint.triggerEnabledCount'], {
              ns: 'deployments',
              enabled: enabledCount,
              total,
            })}
          </div>
          <div className="mt-1 flex flex-col gap-1">{children}</div>
        </div>
      )}
    </>
  )
}
