import type { ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioItem } from '@langgenius/dify-ui/radio-group'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { EffectColor } from './chunk-structure/types'

const HEADER_EFFECT_MAP: Record<EffectColor, string> = {
  [EffectColor.indigo]: 'bg-util-colors-indigo-indigo-600 opacity-50',
  [EffectColor.blueLight]: 'bg-util-colors-blue-light-blue-light-600 opacity-80',
  [EffectColor.orange]: 'bg-util-colors-orange-orange-500 opacity-50',
  [EffectColor.purple]: 'bg-util-colors-purple-purple-600 opacity-80',
}
type OptionCardProps<T> = {
  id: T
  className?: string
  isActive?: boolean
  icon?: ReactNode
  iconActiveColor?: string
  title: string
  description?: string
  isRecommended?: boolean
  effectColor?: EffectColor
  showEffectColor?: boolean
  disabled?: boolean
  children?: ReactNode
  showChildren?: boolean
  ref?: React.Ref<HTMLDivElement>
}
const OptionCard = <T,>({
  id,
  className,
  isActive,
  icon,
  iconActiveColor,
  title,
  description,
  isRecommended,
  effectColor,
  showEffectColor,
  disabled,
  children,
  showChildren,
  ref,
}: OptionCardProps<T>) => {
  const { t } = useTranslation(['datasetCreation'])
  const titleId = React.useId()
  const descriptionId = React.useId()

  return (
    <div
      ref={ref}
      className={cn(
        'min-w-0 overflow-hidden rounded-xl border border-components-option-card-option-border bg-components-option-card-option-bg',
        isActive &&
          'border border-components-option-card-option-selected-border ring-[1px] ring-components-option-card-option-selected-border',
        disabled && 'cursor-not-allowed opacity-50',
      )}
    >
      <RadioItem<T>
        nativeButton
        render={<button type="button" />}
        value={id}
        disabled={disabled}
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        className={cn(
          'relative flex w-full rounded-t-xl border-0 bg-transparent p-2 text-start outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          className,
        )}
      >
        {effectColor && showEffectColor && (
          <span
            className={cn(
              'absolute -inset-s-0.5 -top-0.5 h-14 w-14 rounded-full blur-[80px]',
              `${HEADER_EFFECT_MAP[effectColor]}`,
            )}
          />
        )}
        {!!icon && (
          <span
            className={cn(
              'flex size-6 shrink-0 items-center justify-center text-text-tertiary',
              isActive && iconActiveColor,
            )}
          >
            {icon}
          </span>
        )}
        <span className="flex min-w-0 grow flex-col gap-y-0.5 py-px">
          <span className="flex items-center gap-x-1">
            <span id={titleId} className="system-sm-medium text-text-secondary">
              {title}
            </span>
            {isRecommended && (
              <span className="badge h-4.5 badge-m border-text-accent-secondary px-1.25 py-0.5 system-2xs-medium text-text-accent-secondary">
                {t(($) => $['stepTwo.recommend'], { ns: 'datasetCreation' })}
              </span>
            )}
          </span>
          {description && (
            <span id={descriptionId} className="system-xs-regular text-text-tertiary">
              {description}
            </span>
          )}
        </span>
      </RadioItem>
      {!!(children && showChildren) && (
        <div
          role="presentation"
          className="relative rounded-b-xl bg-components-panel-bg p-4"
          onKeyDown={(event) => {
            // Keep parameter arrow keys from navigating the enclosing radio group.
            if (event.key.startsWith('Arrow')) event.stopPropagation()
          }}
        >
          <span
            aria-hidden
            className="absolute inset-s-3.5 -top-2.75 i-custom-vender-knowledge-arrow-shape size-4 text-components-panel-bg"
          />
          {children}
        </div>
      )}
    </div>
  )
}

export default React.memo(OptionCard) as typeof OptionCard
