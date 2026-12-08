'use client'
import type { MeterTone } from '@langgenius/dify-ui/meter'
import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Meter, MeterIndicator, MeterTrack } from '@langgenius/dify-ui/meter'
import { createContext, use, useId } from 'react'

const UsageCardLabelIdContext = createContext<string | null>(null)

function useUsageCardLabelId() {
  const labelId = use(UsageCardLabelIdContext)
  if (!labelId) throw new Error('UsageCard parts must be rendered inside UsageCard.')
  return labelId
}

type UsageCardProps = {
  className?: string
  iconClassName?: string
  children: ReactNode
}

export function UsageCard({ className, iconClassName, children }: UsageCardProps) {
  const labelId = useId()

  return (
    <UsageCardLabelIdContext value={labelId}>
      <div
        role="group"
        aria-labelledby={labelId}
        className={cn('flex flex-col gap-2 rounded-xl bg-components-panel-bg p-4', className)}
      >
        {iconClassName ? (
          <span aria-hidden className={cn(iconClassName, 'size-4 text-text-tertiary')} />
        ) : null}
        {children}
      </div>
    </UsageCardLabelIdContext>
  )
}

export function UsageCardHeader({ children }: { children: ReactNode }) {
  return (
    <div className="flex items-center gap-1 system-xs-medium text-text-tertiary">{children}</div>
  )
}

export function UsageCardLabel({ children }: { children: ReactNode }) {
  return <span id={useUsageCardLabelId()}>{children}</span>
}

export function UsageCardHelp({ children }: { children: ReactNode }) {
  const labelId = useUsageCardLabelId()

  return (
    <Infotip>
      <InfotipTrigger aria-labelledby={labelId} />
      <InfotipContent aria-labelledby={labelId} className="w-45">
        {children}
      </InfotipContent>
    </Infotip>
  )
}

export function UsageCardValue({ children }: { children: ReactNode }) {
  return (
    <div
      data-testid="billing-quota-value"
      className="flex items-center gap-1 system-md-semibold text-text-primary"
    >
      {children}
    </div>
  )
}

export function UsageCardHint({ children }: { children: ReactNode }) {
  return (
    <span className="ms-auto flex-1 text-end system-xs-regular text-text-tertiary">{children}</span>
  )
}

type UsageCardMeterProps = {
  value: number
  max: number
  tone: MeterTone
  valueText: string
}

export function UsageCardMeter({ value, max, tone, valueText }: UsageCardMeterProps) {
  return (
    <Meter
      value={value}
      max={max}
      aria-labelledby={useUsageCardLabelId()}
      getAriaValueText={() => valueText}
    >
      <MeterTrack>
        <MeterIndicator tone={tone} />
      </MeterTrack>
    </Meter>
  )
}
