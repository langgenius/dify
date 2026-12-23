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
  UsageCardIcon,
  UsageCardLabel,
  UsageCardMeter,
  UsageCardTrack,
  UsageCardValue,
} from './usage-card'

type Props = {
  className?: string
  iconClassName?: string
  name: string
  tooltip?: string
  quota: BillingQuota
  unlimitedText?: string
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
  unlimitedText,
  unit = '',
  storageMode = false,
  storageThreshold = 50,
  storageTooltip,
  isSandboxPlan = false,
  usageUnknown = false,
}: Props) {
  const { t } = useTranslation(['billing'])
  const { usage, limit, resetInDays } = quota

  const isUnlimited = limit === 'unlimited'
  const isStorageThresholdShown = !usageUnknown && !isUnlimited && storageMode
  const isBelowThreshold = isStorageThresholdShown && usage < storageThreshold
  const isSandboxFull = isStorageThresholdShown && isSandboxPlan && usage >= storageThreshold
  const storageHelp = isStorageThresholdShown ? storageTooltip : undefined

  const shownUsage = isSandboxFull ? storageThreshold : usage
  const shownTotal = isUnlimited
    ? t(($) => $['plansCommon.unlimited'], { ns: 'billing' })
    : isSandboxFull
      ? `${storageThreshold} ${unit}`
      : `${limit}${unit}`
  const resetText =
    typeof resetInDays === 'number'
      ? t(($) => $['usagePage.resetsIn'], { ns: 'billing', count: resetInDays })
      : undefined

  // Zero count quotas have no remaining capacity; storage keeps its separate limit convention.
  const isZeroQuota = !storageMode && limit === 0
  const meterMax = isSandboxFull ? storageThreshold : isUnlimited || limit <= 0 ? 1 : limit
  const meterValue = isSandboxFull || isZeroQuota ? meterMax : usage
  const ratio = meterValue / meterMax
  const tone: MeterTone = ratio >= 1 ? 'error' : ratio >= 0.8 ? 'warning' : 'neutral'

  return (
    <UsageCard className={className}>
      {iconClassName ? <UsageCardIcon className={iconClassName} /> : null}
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
        ) : isUnlimited ? (
          <span>{unlimitedText ?? shownTotal}</span>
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
        <UsageCardTrack>
          <div
            className={cn(
              'h-1 rounded-md bg-progress-bar-indeterminate-stripe',
              isSandboxPlan ? 'w-full' : 'w-7.5',
            )}
          />
        </UsageCardTrack>
      ) : isUnlimited ? (
        <UsageCardTrack />
      ) : (
        <UsageCardMeter
          value={meterValue}
          max={meterMax}
          tone={tone}
          aria-valuetext={`${shownUsage} / ${shownTotal}`}
        />
      )}
    </UsageCard>
  )
}
