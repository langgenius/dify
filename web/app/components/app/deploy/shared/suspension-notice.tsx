'use client'

import type { Operator } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { Alert, AlertActions, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import { buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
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
  if (!suspendedAt) {
    return (
      <span className="inline-flex items-center gap-1 system-xs-semibold-uppercase text-util-colors-orange-orange-700">
        <StatusDot size="small" status="warning" />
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
            className="inline-flex items-center gap-1 rounded-xs system-xs-semibold-uppercase text-util-colors-orange-orange-700 outline-hidden focus-visible:ring-2 focus-visible:ring-state-accent-solid"
          >
            <StatusDot size="small" status="warning" />
            <span className="underline decoration-dotted underline-offset-2">
              {t(($) => $['studio.suspended'])}
            </span>
          </button>
        }
      />
      <PopoverContent className="px-3 py-2 system-xs-regular text-text-secondary">
        <PopoverDescription>{description}</PopoverDescription>
      </PopoverContent>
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
  const description =
    noticeVariant === 'accessPoint'
      ? t(($) => $['studio.pauseNotice.accessPoint'])
      : noticeVariant === 'publish'
        ? t(($) => $['studio.pauseNotice.publish'])
        : t(($) => $['studio.pauseNotice.deploy'])

  return (
    <div className={className}>
      <Alert type="warning">
        <AlertTitle>{t(($) => $['studio.pauseNotice.title'])}</AlertTitle>
        <AlertDescription>{description}</AlertDescription>
        {canDeploy && (
          <AlertActions>
            <Link
              href={`/app/${appId}/deploy`}
              className={cn(buttonVariants({ size: 'small', variant: 'secondary' }), 'mt-1 gap-1')}
            >
              {t(($) => $['studio.pauseNotice.goToDeploy'])}
              <span aria-hidden className="i-ri-arrow-right-line size-3" />
            </Link>
          </AlertActions>
        )}
      </Alert>
    </div>
  )
}
