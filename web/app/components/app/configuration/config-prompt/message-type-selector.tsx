'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useBoolean, useClickAway } from 'ahooks'
import * as React from 'react'
import { PromptRole } from '@/models/debug'

type Props = Readonly<{
  value: PromptRole
  onChange: (value: PromptRole) => void
}>

const allTypes = [PromptRole.system, PromptRole.user, PromptRole.assistant]
const MessageTypeSelector: FC<Props> = ({ value, onChange }) => {
  const [showOption, { setFalse: setHide, toggle: toggleShow }] = useBoolean(false)
  const ref = React.useRef(null)
  useClickAway(() => {
    setHide()
  }, ref)
  return (
    <div className="relative -inset-s-2" ref={ref}>
      <button
        type="button"
        onClick={toggleShow}
        className={cn(
          showOption && 'bg-indigo-100',
          'flex h-7 w-full items-center space-x-0.5 rounded-lg ps-1.5 pe-1 text-start text-indigo-800 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        )}
      >
        <div className="text-sm font-semibold uppercase">{value}</div>
        <span
          aria-hidden
          className="i-custom-vender-line-arrows-chevron-selector-vertical size-3"
        />
      </button>
      {showOption && (
        <div className="absolute top-7.5 z-10 rounded-lg border border-components-panel-border bg-components-panel-bg p-1 shadow-lg">
          {allTypes.map((type) => (
            <button
              type="button"
              key={type}
              onClick={() => {
                setHide()
                onChange(type)
              }}
              className="flex h-9 w-full min-w-11 items-center rounded-lg px-3 text-start text-sm font-medium text-text-secondary uppercase hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            >
              {type}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
export default React.memo(MessageTypeSelector)
