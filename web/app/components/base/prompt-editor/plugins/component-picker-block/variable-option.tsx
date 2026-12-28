import type { JSX } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { escapeRegExp } from 'es-toolkit/string'

type VariableMenuItemProps = {
  id?: string
  optionIndex?: number
  title: string
  icon?: JSX.Element
  extraElement?: JSX.Element
  isSelected: boolean
  queryString: string | null
  onClick: () => void
  onMouseEnter?: () => void
}

export function VariableMenuItem({
  id,
  optionIndex,
  title,
  icon,
  extraElement,
  isSelected,
  queryString,
  onClick,
  onMouseEnter,
}: VariableMenuItemProps) {
  let before = title
  let middle = ''
  let after = ''

  if (queryString) {
    const match = new RegExp(escapeRegExp(queryString), 'i').exec(title)

    if (match) {
      before = title.substring(0, match.index)
      middle = match[0]
      after = title.substring(match.index + match[0].length)
    }
  }

  return (
    <button
      id={id}
      type="button"
      role="option"
      aria-selected={isSelected}
      data-option-index={optionIndex}
      className={cn(
        'flex h-6 w-full items-center rounded-md border-0 bg-transparent px-3 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        isSelected && 'bg-state-base-hover',
      )}
      tabIndex={-1}
      onMouseEnter={onMouseEnter}
      onClick={onClick}
    >
      <span aria-hidden className="me-2">
        {icon}
      </span>
      <span className="sr-only">{title}</span>
      <span
        aria-hidden
        className="grow truncate system-sm-regular text-text-secondary"
        title={title}
      >
        {before}
        <span className="text-text-accent">{middle}</span>
        {after}
      </span>
      {extraElement}
    </button>
  )
}
