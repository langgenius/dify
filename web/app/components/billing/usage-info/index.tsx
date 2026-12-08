'use client'
import type { MeterTone } from '@langgenius/dify-ui/meter'
import type { ReactNode } from 'react'
import type { BillingQuota } from '../quota'
import { cn } from '@langgenius/dify-ui/cn'
import { Meter, MeterIndicator, MeterTrack } from '@langgenius/dify-ui/meter'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import UsageCard from './usage-card'

type Props = {
  className?: string
  iconClassName: string
  name: string
  tooltip?: string
  quota: BillingQuota
  unit?: string
  unitPosition?: 'inline' | 'suffix'
  resetHint?: string
  hideIcon?: boolean
  // Props for the 50MB threshold display logic
  storageMode?: boolean
  storageThreshold?: number
  storageTooltip?: string
  isSandboxPlan?: boolean
  usageUnknown?: boolean
}

const UsageInfo = ({
  className,
  iconClassName,
  name,
  tooltip,
  quota,
  unit,
  unitPosition = 'suffix',
  resetHint,
  hideIcon = false,
  storageMode = false,
  storageThreshold = 50,
  storageTooltip,
  isSandboxPlan = false,
  usageUnknown = false,
}: Props) => {
  const { t } = useTranslation(['billing'])
  const { usage, limit, resetInDays } = quota

  const isBelowThreshold = !usageUnknown && storageMode && usage < storageThreshold
  const isSandboxFull = !usageUnknown && storageMode && isSandboxPlan && usage >= storageThreshold
  const storageHelp = !usageUnknown && storageMode ? storageTooltip : undefined

  // Zero count quotas have no remaining capacity; storage keeps its separate limit convention.
  const isZeroQuota = !storageMode && limit === 0
  const rawPercent = limit !== 'unlimited' && limit > 0 ? (usage / limit) * 100 : 0
  const effectivePercent = isSandboxFull || isZeroQuota ? 100 : Math.min(rawPercent, 100)
  const tone: MeterTone =
    effectivePercent >= 100 ? 'error' : effectivePercent >= 80 ? 'warning' : 'neutral'

  const isUnlimited = limit === 'unlimited'
  let totalDisplay: string | number = isUnlimited
    ? t(($) => $['plansCommon.unlimited'], { ns: 'billing' })
    : limit
  if (!isUnlimited && unit && unitPosition === 'inline') totalDisplay = `${limit}${unit}`
  const showUnit = !!unit && !isUnlimited && unitPosition === 'suffix'
  const resetText =
    resetHint ??
    (typeof resetInDays === 'number'
      ? t(($) => $['usagePage.resetsIn'], { ns: 'billing', count: resetInDays })
      : undefined)

  const rightInfo: ReactNode = resetText ? (
    <div className="ms-auto flex-1 text-end system-xs-regular text-text-tertiary">{resetText}</div>
  ) : showUnit ? (
    <div className="ms-auto system-xs-medium text-text-tertiary">{unit}</div>
  ) : null

  const usageDisplay: ReactNode = (() => {
    if (usageUnknown) return <span>--</span>

    if (storageMode) {
      if (isSandboxFull) {
        return (
          <div className="flex items-center gap-1">
            <span>{storageThreshold}</span>
            <span className="system-md-regular text-text-quaternary">/</span>
            <span>
              {storageThreshold} {unit}
            </span>
          </div>
        )
      }
      if (isBelowThreshold) {
        return (
          <div className="flex items-center gap-1">
            <span>&lt; {storageThreshold}</span>
            {!isSandboxPlan && (
              <>
                <span className="system-md-regular text-text-quaternary">/</span>
                <span>{totalDisplay}</span>
              </>
            )}
            {isSandboxPlan && <span>{unit}</span>}
          </div>
        )
      }
      return (
        <div className="flex items-center gap-1">
          <span>{usage}</span>
          <span className="system-md-regular text-text-quaternary">/</span>
          <span>{totalDisplay}</span>
        </div>
      )
    }

    return (
      <div className="flex items-center gap-1">
        <span>{usage}</span>
        <span className="system-md-regular text-text-quaternary">/</span>
        <span>{totalDisplay}</span>
      </div>
    )
  })()

  const bar: ReactNode = isBelowThreshold ? (
    // Decorative "< N MB" placeholder — not a meter, not a progressbar.
    <div aria-hidden="true" className="overflow-hidden rounded-md bg-components-progress-bar-bg">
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
    <Meter value={effectivePercent} max={100} aria-label={name}>
      <MeterTrack>
        <MeterIndicator tone={tone} />
      </MeterTrack>
    </Meter>
  )

  return (
    <UsageCard
      className={className}
      iconClassName={hideIcon ? undefined : iconClassName}
      name={name}
      help={
        tooltip || storageHelp ? (
          <>
            {tooltip ? <p>{tooltip}</p> : null}
            {storageHelp ? <p>{storageHelp}</p> : null}
          </>
        ) : undefined
      }
      value={usageDisplay}
      aside={rightInfo}
      footer={!usageUnknown && bar}
    />
  )
}
export default memo(UsageInfo)
