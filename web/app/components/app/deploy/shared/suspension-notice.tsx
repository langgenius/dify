'use client'

import type { Operator } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { InfotipContent } from '@langgenius/dify-ui/infotip'
import { Popover, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import { useEnvironmentSuspended } from './use-environment-suspended'

export function PausedStateIndicator({
  suspendedAt,
  suspendedBy,
}: {
  suspendedAt?: number
  suspendedBy?: Operator
}) {
  const { t } = useTranslation(['deployments'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const labelId = useId()
  if (!suspendedAt) {
    return (
      <span className="inline-flex items-center gap-1 system-xs-semibold-uppercase text-util-colors-warning-warning-600">
        <span className="inline-flex size-3 shrink-0 items-center justify-center">
          <StatusDot size="medium" status="warning" />
        </span>
        <span>{t(($) => $['studio.suspended'])}</span>
      </span>
    )
  }
  const description = t(
    ($) =>
      $[
        suspendedBy?.type === 'OPERATOR_TYPE_DASHBOARD_ACCOUNT'
          ? 'studio.pausedFromDashboard'
          : 'studio.pausedBy'
      ],
    {
      name: suspendedBy?.display_name ?? '--',
      time: formatTimeFromNow(suspendedAt * 1000),
    },
  )

  return (
    <Popover>
      <PopoverTrigger
        openOnHover
        render={
          <button
            type="button"
            className="inline-flex cursor-help items-center gap-1 rounded-xs system-xs-semibold-uppercase text-util-colors-warning-warning-600"
          >
            <span className="inline-flex size-3 shrink-0 items-center justify-center">
              <StatusDot size="medium" status="warning" />
            </span>
            <span id={labelId} className="underline decoration-dotted underline-offset-3">
              {t(($) => $['studio.suspended'])}
            </span>
          </button>
        }
      />
      <InfotipContent side="top" align="center" sideOffset={4} aria-labelledby={labelId}>
        <div className="px-0.5">{description}</div>
      </InfotipContent>
    </Popover>
  )
}

export function SuspensionNotice({
  appId,
  environmentId,
  accessPoint = false,
  variant,
  canDeploy = true,
  enabled = true,
  preferListQuery = true,
  className,
}: {
  appId?: string
  environmentId: string
  accessPoint?: boolean
  variant?: 'accessPoint' | 'deploy' | 'publish'
  canDeploy?: boolean
  enabled?: boolean
  preferListQuery?: boolean
  className?: string
}) {
  const { t } = useTranslation(['deployments'])
  const suspended = useEnvironmentSuspended(appId, environmentId, {
    enabled,
    preferListQuery,
  })
  if (!suspended || !appId) return null

  const noticeVariant = variant ?? (accessPoint ? 'accessPoint' : 'deploy')
  const isAccessPoint = noticeVariant === 'accessPoint'
  const description = isAccessPoint
    ? t(($) => $['studio.pauseNotice.accessPoint'])
    : noticeVariant === 'publish'
      ? t(($) => $['studio.pauseNotice.publish'])
      : t(($) => $['studio.pauseNotice.deploy'])

  const content = (
    <>
      {isAccessPoint ? (
        <div className="system-sm-medium wrap-break-word text-text-primary">
          {t(($) => $['studio.pauseNotice.title'])}
        </div>
      ) : (
        <AlertTitle>{t(($) => $['studio.pauseNotice.title'])}</AlertTitle>
      )}
      <AlertDescription>{description}</AlertDescription>
      {canDeploy && (
        <AlertActions>
          <Link
            href={`/app/${appId}/deploy`}
            className={cn(
              buttonVariants({
                size: 'small',
                variant: isAccessPoint ? 'primary' : 'secondary',
              }),
              !isAccessPoint && 'mt-1',
            )}
          >
            {t(($) => $['studio.pauseNotice.goToDeploy'])}
            <span
              aria-hidden
              className={cn('i-ri-arrow-right-line', isAccessPoint ? 'size-3.5' : 'size-3')}
            />
          </Link>
        </AlertActions>
      )}
    </>
  )

  return (
    <div className={className}>
      {isAccessPoint ? (
        <div
          role="status"
          className="relative flex items-start gap-0.5 overflow-hidden rounded-xl border border-components-panel-border bg-components-panel-bg-blur p-2 shadow-xs shadow-shadow-shadow-3 backdrop-blur-[5px]"
        >
          <div
            aria-hidden="true"
            className="absolute -inset-px bg-linear-108 from-components-badge-status-light-warning-halo to-background-gradient-mask-transparent opacity-40"
          />
          <div className="relative flex shrink-0 items-center justify-center p-1">
            <span
              aria-hidden
              className="i-ri-pause-circle-fill size-4 text-text-warning-secondary"
            />
          </div>
          <div className="relative flex min-w-0 flex-1 flex-col gap-1 px-0.5 py-1">{content}</div>
        </div>
      ) : (
        <Alert type="warning">{content}</Alert>
      )}
    </div>
  )
}
