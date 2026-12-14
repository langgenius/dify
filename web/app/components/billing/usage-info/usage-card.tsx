'use client'
import type { MeterProps, MeterTone } from '@langgenius/dify-ui/meter'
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
  children: ReactNode
}

export function UsageCard({ className, children }: UsageCardProps) {
  const labelId = useId()

  return (
    <UsageCardLabelIdContext value={labelId}>
      <div
        role="group"
        aria-labelledby={labelId}
        className={cn('flex flex-col gap-2 rounded-lg bg-components-panel-bg p-4', className)}
      >
        {children}
      </div>
    </UsageCardLabelIdContext>
  )
}

export function UsageCardIcon({ className }: { className: string }) {
  return <span aria-hidden className={cn(className, 'size-4 text-text-tertiary')} />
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

type UsageCardMeterProps = Pick<MeterProps, 'value' | 'max' | 'aria-valuetext'> & {
  tone: MeterTone
}

export function UsageCardMeter({ tone, ...props }: UsageCardMeterProps) {
  return (
    <Meter {...props} aria-labelledby={useUsageCardLabelId()}>
      <MeterTrack>
        <MeterIndicator tone={tone} />
      </MeterTrack>
    </Meter>
  )
}

export function UsageCardTrack({ children }: { children?: ReactNode }) {
  return (
    <div
      aria-hidden="true"
      className="h-1 overflow-hidden rounded-md bg-components-progress-bar-bg"
    >
      {children}
    </div>
  )
}
