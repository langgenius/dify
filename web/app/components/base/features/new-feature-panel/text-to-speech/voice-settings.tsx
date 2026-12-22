'use client'
import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { ReactElement } from 'react'
import type { OnFeaturesChange } from '@/app/components/base/features/types'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { memo, useRef } from 'react'
import ParamConfigContent from './param-config-content'

type VoiceSettingsProps = {
  open: boolean
  onOpen: (state: boolean) => void
  onChange?: OnFeaturesChange
  disabled?: boolean
  children?: React.ReactNode
  trigger?: ReactElement
  placementLeft?: boolean
}
const VoiceSettings = ({
  open,
  onOpen,
  onChange,
  disabled,
  children,
  trigger,
  placementLeft = true,
}: VoiceSettingsProps) => {
  const actionsRef = useRef<PopoverActions>(null)

  return (
    <Popover
      open={open}
      actionsRef={actionsRef}
      onOpenChange={(nextOpen, details) => {
        if (disabled && details.reason !== 'imperative-action') {
          details.cancel()
          return
        }
        onOpen(nextOpen)
      }}
    >
      <PopoverTrigger
        disabled={disabled}
        nativeButton={!!trigger}
        render={trigger ?? <div className="flex">{children}</div>}
      />
      <PopoverContent
        side={placementLeft ? 'left' : 'top'}
        sideOffset={placementLeft ? 32 : 4}
        className="border-none bg-transparent shadow-none"
      >
        <div className="w-90 rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-4 shadow-2xl">
          <ParamConfigContent onClose={() => actionsRef.current?.close()} onChange={onChange} />
        </div>
      </PopoverContent>
    </Popover>
  )
}
export default memo(VoiceSettings)
