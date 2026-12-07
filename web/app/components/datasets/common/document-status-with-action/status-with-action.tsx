'use client'
import type { FC } from 'react'
import { Separator } from '@langgenius/dify-ui/separator'
import * as React from 'react'

type Status = 'success' | 'error' | 'warning' | 'info'
type Props = Readonly<{
  type?: Status
  description: string
  actionText?: string
  onAction?: () => void
  disabled?: boolean
}>

const StatusConfigMap: Record<Status, { icon: React.ReactNode; gradientClass: string }> = {
  success: {
    icon: (
      <span aria-hidden="true" className="i-ri-checkbox-circle-fill size-4 text-text-success" />
    ),
    gradientClass:
      'bg-[linear-gradient(92deg,rgba(23,178,106,0.25)_0%,rgba(255,255,255,0.00)_100%)]',
  },
  error: {
    icon: (
      <span aria-hidden="true" className="i-ri-error-warning-fill size-4 text-text-destructive" />
    ),
    gradientClass:
      'bg-[linear-gradient(92deg,rgba(240,68,56,0.25)_0%,rgba(255,255,255,0.00)_100%)]',
  },
  warning: {
    icon: (
      <span aria-hidden="true" className="i-ri-alert-fill size-4 text-text-warning-secondary" />
    ),
    gradientClass:
      'bg-[linear-gradient(92deg,rgba(247,144,9,0.25)_0%,rgba(255,255,255,0.00)_100%)]',
  },
  info: {
    icon: <span aria-hidden="true" className="i-ri-information-2-fill size-4 text-text-accent" />,
    gradientClass:
      'bg-[linear-gradient(92deg,rgba(11,165,236,0.25)_0%,rgba(255,255,255,0.00)_100%)]',
  },
}

const StatusAction: FC<Props> = ({
  type = 'info',
  description,
  actionText,
  onAction,
  disabled,
}) => {
  const { icon, gradientClass } = StatusConfigMap[type]
  return (
    <div className="relative flex h-8.5 items-center rounded-lg border border-components-panel-border bg-components-panel-bg-blur ps-2 pe-3 shadow-xs">
      <div className={`absolute inset-0 rounded-lg opacity-40 ${gradientClass}`} />
      <div className="relative z-10 flex h-full items-center space-x-2">
        {icon}
        <div className="text-[13px] font-normal text-text-secondary">{description}</div>
        {onAction && actionText && (
          <>
            <Separator decorative orientation="vertical" className="mx-2 h-4" />
            <button
              type="button"
              disabled={disabled}
              onClick={onAction}
              className="text-start text-[13px] font-semibold text-text-accent disabled:cursor-not-allowed disabled:text-text-disabled"
            >
              {actionText}
            </button>
          </>
        )}
      </div>
    </div>
  )
}
export default React.memo(StatusAction)
