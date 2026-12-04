'use client'
import type { VariantProps } from 'class-variance-authority'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { cva } from 'class-variance-authority'
import * as React from 'react'
import { useCallback } from 'react'

const variants = cva([], {
  variants: {
    align: {
      left: 'justify-start',
      center: 'justify-center',
      right: 'justify-end',
    },
  },
  defaultVariants: {
    align: 'center',
  },
})

type Props = Readonly<{
  className?: string
  title: string
  onSelect: () => void
  selected: boolean
  disabled?: boolean
  align?: 'left' | 'center' | 'right'
  tooltip?: string
}> &
  VariantProps<typeof variants>

const OptionCard: FC<Props> = ({
  className,
  title,
  onSelect,
  selected,
  disabled,
  align = 'center',
  tooltip,
}) => {
  const titleId = React.useId()

  const handleSelect = useCallback(() => {
    if (selected || disabled) return
    onSelect()
  }, [onSelect, selected, disabled])

  return (
    <div
      className={cn(
        'flex h-8 cursor-default items-center rounded-md border border-components-option-card-option-border bg-components-option-card-option-bg px-2 system-sm-regular text-text-secondary',
        !selected &&
          !disabled &&
          'cursor-pointer hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover hover:shadow-xs',
        selected &&
          !disabled &&
          'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg system-sm-medium shadow-xs',
        disabled && 'text-text-disabled',
        variants({ align }),
        className,
      )}
    >
      <button
        type="button"
        disabled={disabled}
        aria-pressed={selected}
        onClick={handleSelect}
        className={cn(
          'flex min-w-0 flex-1 items-center self-stretch rounded-sm focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          variants({ align }),
        )}
      >
        <span id={titleId}>{title}</span>
      </button>
      {tooltip && (
        <Infotip>
          <InfotipTrigger aria-labelledby={titleId} />
          <InfotipContent aria-labelledby={titleId} className="w-60">
            {tooltip}
          </InfotipContent>
        </Infotip>
      )}
    </div>
  )
}

export default React.memo(OptionCard)
