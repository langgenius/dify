import type { JSX } from 'react'
import { cn } from '@langgenius/dify-ui/cn'

type PromptMenuItemProps = {
  id?: string
  optionIndex?: number
  icon: JSX.Element
  title: string
  disabled?: boolean
  isSelected: boolean
  onClick: () => void
  onMouseEnter?: () => void
}

export function PromptMenuItem({
  id,
  optionIndex,
  icon,
  title,
  disabled,
  isSelected,
  onClick,
  onMouseEnter,
}: PromptMenuItemProps) {
  return (
    <button
      id={id}
      type="button"
      role="option"
      aria-selected={isSelected && !disabled}
      disabled={disabled}
      data-option-index={optionIndex}
      className={cn(
        'flex h-6 w-full items-center rounded-md border-0 bg-transparent px-3 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        isSelected && !disabled && 'bg-state-base-hover',
        disabled && 'cursor-not-allowed opacity-30',
      )}
      tabIndex={-1}
      onMouseEnter={
        onMouseEnter
          ? () => {
              if (disabled) return
              onMouseEnter()
            }
          : undefined
      }
      onClick={() => {
        if (disabled) return
        onClick()
      }}
    >
      {icon}
      <span className="ms-1 system-sm-regular text-text-secondary">{title}</span>
    </button>
  )
}
