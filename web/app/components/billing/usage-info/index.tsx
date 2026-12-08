'use client'
import type { MeterTone } from '@langgenius/dify-ui/meter'
import type { BillingQuota } from '../quota'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import {
  UsageCard,
  UsageCardHeader,
  UsageCardHelp,
  UsageCardHint,
  UsageCardLabel,
  UsageCardMeter,
  UsageCardValue,
} from './usage-card'

type Props = {
  className?: string
  iconClassName?: string
  name: string
  tooltip?: string
  quota: BillingQuota
  unit?: string
  // Props for the 50MB threshold display logic
  storageMode?: boolean
  storageThreshold?: number
  storageTooltip?: string
  isSandboxPlan?: boolean
  usageUnknown?: boolean
}

export function UsageInfo({
  className,
  iconClassName,
  name,
  tooltip,
  quota,
  unit = '',
  storageMode = false,
  storageThreshold = 50,
  storageTooltip,
  isSandboxPlan = false,
  usageUnknown = false,
}: Props) {
  const { t } = useTranslation(['billing'])
  const { usage, limit, resetInDays } = quota

  const isBelowThreshold = !usageUnknown && storageMode && usage < storageThreshold
  const isSandboxFull = !usageUnknown && storageMode && isSandboxPlan && usage >= storageThreshold
  const storageHelp = !usageUnknown && storageMode ? storageTooltip : undefined
  const isUnlimited = limit === 'unlimited'

  const total = isUnlimited ? t(($) => $['plansCommon.unlimited'], { ns: 'billing' }) : limit
  const shownUsage = isSandboxFull ? storageThreshold : usage
  const shownTotal = isSandboxFull ? `${storageThreshold} ${unit}` : `${total}${unit}`
  const resetText =
    typeof resetInDays === 'number'
      ? t(($) => $['usagePage.resetsIn'], { ns: 'billing', count: resetInDays })
      : undefined

  // Zero count quotas have no remaining capacity; storage keeps its separate limit convention.
  const isZeroQuota = !storageMode && limit === 0
  const meterMax = isSandboxFull ? storageThreshold : isUnlimited || limit <= 0 ? 1 : limit
  const meterValue = isSandboxFull || isZeroQuota ? meterMax : Math.min(usage, meterMax)
  const ratio = meterValue / meterMax
  const tone: MeterTone = ratio >= 1 ? 'error' : ratio >= 0.8 ? 'warning' : 'neutral'

  return (
    <UsageCard className={className} iconClassName={iconClassName}>
      <UsageCardHeader>
        <UsageCardLabel>{name}</UsageCardLabel>
        {tooltip || storageHelp ? (
          <UsageCardHelp>
            {tooltip ? <p>{tooltip}</p> : null}
            {storageHelp ? <p>{storageHelp}</p> : null}
          </UsageCardHelp>
        ) : null}
      </UsageCardHeader>
      <UsageCardValue>
        {usageUnknown ? (
          <span>--</span>
        ) : (
          <div className="flex items-center gap-1">
            <span>{isBelowThreshold ? `< ${storageThreshold}` : shownUsage}</span>
            {isBelowThreshold && isSandboxPlan ? (
              <span>{unit}</span>
            ) : (
              <>
                <span className="system-md-regular text-text-quaternary">/</span>
                <span>{shownTotal}</span>
              </>
            )}
          </div>
        )}
        {resetText ? <UsageCardHint>{resetText}</UsageCardHint> : null}
      </UsageCardValue>
      {usageUnknown ? null : isBelowThreshold ? (
        <div
          aria-hidden="true"
          className="overflow-hidden rounded-md bg-components-progress-bar-bg"
        >
          <div
            className={cn(
              'h-1 rounded-md bg-progress-bar-indeterminate-stripe',
              isSandboxPlan ? 'w-full' : 'w-7.5',
            )}
          />
        </div>
      ) : isUnlimited ? (
        <div aria-hidden="true" className="h-1 rounded-md bg-components-progress-bar-bg" />
      ) : (
        <UsageCardMeter
          value={meterValue}
          max={meterMax}
          tone={tone}
          valueText={`${shownUsage} / ${shownTotal}`}
        />
      )}
    </UsageCard>
  )
}
