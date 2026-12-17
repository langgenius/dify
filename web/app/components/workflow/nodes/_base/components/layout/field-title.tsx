import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { memo, useId, useState } from 'react'

export type FieldTitleProps = {
  title?: string
  operation?: ReactNode
  subTitle?: string | ReactNode
  tooltip?: string
  warningDot?: boolean
  showArrow?: boolean
  disabled?: boolean
  collapsed?: boolean
  onCollapse?: (collapsed: boolean) => void
}
export const FieldTitle = memo(
  ({
    title,
    operation,
    subTitle,
    tooltip,
    warningDot,
    showArrow,
    disabled,
    collapsed,
    onCollapse,
  }: FieldTitleProps) => {
    const titleId = useId()

    const [collapsedLocal, setCollapsedLocal] = useState(true)
    const collapsedMerged = collapsed !== undefined ? collapsed : collapsedLocal
    const isCollapsible = Boolean(showArrow || onCollapse)

    const headingContent = (
      <>
        <span id={titleId} className="relative">
          {warningDot && (
            <span className="absolute -inset-s-2.25 top-1/2 size-1.25 -translate-y-1/2 rounded-full bg-text-warning-secondary" />
          )}
          {title}
        </span>
        {showArrow && (
          <span
            aria-hidden
            className={cn(
              'i-custom-vender-solid-general-arrow-down-round-fill size-4 text-text-quaternary group-hover/collapse:text-text-secondary',
              collapsedMerged && 'rotate-270',
            )}
          />
        )}
      </>
    )

    return (
      <div className={cn('mb-0.5', !!subTitle && 'mb-1')}>
        <div className="group/collapse relative flex items-center justify-between py-1">
          <div className="flex items-center system-sm-semibold-uppercase text-text-secondary">
            {isCollapsible ? (
              <button
                type="button"
                aria-expanded={!collapsedMerged}
                disabled={disabled}
                className="flex items-center rounded-sm border-0 bg-transparent p-0 text-start text-inherit uppercase after:absolute after:inset-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed"
                onClick={() => {
                  if (!disabled) {
                    setCollapsedLocal(!collapsedMerged)
                    onCollapse?.(!collapsedMerged)
                  }
                }}
              >
                {headingContent}
              </button>
            ) : (
              headingContent
            )}
            {tooltip && (
              <Infotip>
                <InfotipTrigger aria-labelledby={titleId} className="relative z-1 ms-1" />
                <InfotipContent aria-labelledby={titleId}>{tooltip}</InfotipContent>
              </Infotip>
            )}
          </div>
          {!!operation && <div className="relative z-1">{operation}</div>}
        </div>
        {subTitle}
      </div>
    )
  },
)
