'use client'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { memo } from 'react'
import { PromptRole } from '@/models/debug'

type Props = {
  value: PromptRole
  onChange: (value: PromptRole) => void
}

const allTypes = [PromptRole.system, PromptRole.user, PromptRole.assistant]
const MessageTypeSelector = ({ value, onChange }: Props) => {
  return (
    <Menu>
      <MenuTrigger
        render={
          <button
            type="button"
            className="relative -inset-s-2 flex h-7 items-center space-x-0.5 rounded-lg ps-1.5 pe-1 text-start text-indigo-800 data-popup-open:bg-indigo-100"
          >
            <span className="text-sm font-semibold uppercase">{value}</span>
            <span
              aria-hidden
              className="i-custom-vender-line-arrows-chevron-selector-vertical size-3"
            />
          </button>
        }
      />
      <MenuContent align="start" sideOffset={2} className="min-w-11">
        <MenuRadioGroup<PromptRole>
          value={value}
          onValueChange={(nextValue) => {
            onChange(nextValue)
          }}
        >
          {allTypes.map((type) => (
            <MenuRadioItem<PromptRole>
              key={type}
              value={type}
              closeOnClick
              className="h-9 px-3 text-sm font-medium text-text-secondary uppercase"
            >
              {type}
            </MenuRadioItem>
          ))}
        </MenuRadioGroup>
      </MenuContent>
    </Menu>
  )
}
export default memo(MessageTypeSelector)
