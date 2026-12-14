import { memo } from 'react'

type PromptMenuItemMenuItemProps = {
  icon: React.JSX.Element
  title: string
  disabled?: boolean
  isSelected: boolean
  onClick: () => void
  onMouseEnter: () => void
  setRefElement?: (element: HTMLButtonElement | null) => void
}
export const PromptMenuItem = memo(
  ({
    icon,
    title,
    disabled,
    isSelected,
    onClick,
    onMouseEnter,
    setRefElement,
  }: PromptMenuItemMenuItemProps) => {
    return (
      <button
        type="button"
        role="option"
        aria-selected={isSelected && !disabled}
        disabled={disabled}
        className={`flex h-6 w-full items-center rounded-md border-0 bg-transparent px-3 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid ${isSelected && !disabled ? 'bg-state-base-hover!' : ''} ${disabled ? 'cursor-not-allowed opacity-30' : ''} `}
        tabIndex={-1}
        ref={setRefElement}
        onMouseEnter={() => {
          if (disabled) return
          onMouseEnter()
        }}
        onMouseDown={(e) => {
          e.preventDefault()
          e.stopPropagation()
        }}
        onClick={() => {
          if (disabled) return
          onClick()
        }}
      >
        {icon}
        <span className="ms-1 text-[13px] text-text-secondary">{title}</span>
      </button>
    )
  },
)
PromptMenuItem.displayName = 'PromptMenuItem'
