'use client'

import type { ReactNode } from 'react'
import type { NewKnowledgeStartMode } from '../../routes'
import { cn } from '@langgenius/dify-ui/cn'
import { RadioControl, RadioItem } from '@langgenius/dify-ui/radio-group'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'

export function StartMode({
  children,
  description,
  disabled = false,
  endAdornment,
  icon,
  selected = false,
  title,
  value,
}: {
  children?: ReactNode
  description: string
  disabled?: boolean
  endAdornment?: ReactNode
  icon: string
  selected?: boolean
  title: string
  value: NewKnowledgeStartMode
}) {
  const { t } = useTranslation(['dataset'])
  const titleId = useId()
  const descriptionId = useId()
  const unavailableId = useId()

  return (
    <div
      className={cn(
        'overflow-hidden rounded-xl border border-components-option-card-option-border bg-components-option-card-option-bg transition-colors motion-reduce:transition-none',
        selected &&
          'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg',
      )}
    >
      <RadioItem
        value={value}
        nativeButton
        render={<button type="button" />}
        aria-labelledby={titleId}
        aria-describedby={disabled ? `${descriptionId} ${unavailableId}` : descriptionId}
        disabled={disabled}
        className={cn(
          'relative flex w-full items-center gap-3 px-4 text-start outline-hidden',
          value === 'empty' || !selected ? 'min-h-15.5 py-3' : 'min-h-16 py-3.5',
          'focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          'data-disabled:cursor-not-allowed data-disabled:opacity-50 data-disabled:hover:bg-transparent',
        )}
      >
        <RadioControl aria-hidden />
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border-[0.5px] border-components-option-card-option-border bg-background-default">
          <span aria-hidden className={`${icon} size-4.5 text-text-accent`} />
        </span>
        <span className="min-w-0 flex-1">
          <span id={titleId} className="block system-sm-medium text-text-primary">
            {title}
          </span>
          <span id={descriptionId} className="mt-0.5 block system-xs-regular text-text-tertiary">
            {description}
          </span>
        </span>
        {endAdornment}
        {disabled && (
          <span id={unavailableId} className="ms-3 shrink-0 system-xs-medium text-text-disabled">
            {t(($) => $['cornerLabel.unavailable'], { ns: 'dataset' })}
          </span>
        )}
      </RadioItem>
      {selected && children}
    </div>
  )
}

export function KnowledgeIllustration({ title }: { title: string }) {
  return (
    <div className="flex size-full flex-col items-start bg-background-default" aria-hidden>
      <div className="min-h-0 w-full flex-1 border-b border-divider-subtle" />
      <div className="flex max-h-full w-full shrink-0 flex-col items-start overflow-hidden pb-23.5">
        <div className="flex w-full shrink-0 flex-col items-start gap-4 overflow-hidden py-4 ps-8 pe-32">
          <span className="flex size-14 shrink-0 items-center justify-center rounded-[10px] backdrop-blur-[6px]">
            <span className="flex size-full items-center justify-center rounded-xl border border-dashed border-divider-regular bg-components-card-bg p-1 text-text-accent">
              <span className="i-ri-book-open-line size-6" />
            </span>
          </span>
          <p className="w-full body-2xl-regular font-medium tracking-[-0.09px] text-text-primary">
            {title}
          </p>
        </div>
        <div className="aspect-1489/840 w-full shrink-0 overflow-hidden">
          <img
            alt=""
            className="block size-full max-w-none object-contain"
            src="/images/new-rag/create-knowledge-illustration.svg"
          />
        </div>
      </div>
      <div className="min-h-0 w-full flex-1" />
    </div>
  )
}
