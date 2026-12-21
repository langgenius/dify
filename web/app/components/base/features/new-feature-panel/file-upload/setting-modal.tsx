'use client'
import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { ComponentProps, ReactElement } from 'react'
import type { OnFeaturesChange } from '@/app/components/base/features/types'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { memo, useRef } from 'react'
import SettingContent from './setting-content'

type FileUploadSettingsProps = {
  open: boolean
  onOpen: (state: boolean) => void
  onChange?: OnFeaturesChange
  disabled?: boolean
  children: ReactElement<ComponentProps<'button'>>
  imageUpload?: boolean
}
const FileUploadSettings = ({
  open,
  onOpen,
  onChange,
  disabled,
  children,
  imageUpload,
}: FileUploadSettingsProps) => {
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
      <PopoverTrigger disabled={disabled} render={children} />
      <PopoverContent
        side="left"
        sideOffset={32}
        className="border-none bg-transparent shadow-none"
      >
        <div className="max-h-[calc(100vh-20px)] w-90 overflow-y-auto rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-4 shadow-2xl">
          <SettingContent
            imageUpload={imageUpload}
            onClose={() => actionsRef.current?.close()}
            onChange={(v) => {
              onChange?.(v)
              actionsRef.current?.close()
            }}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}
export default memo(FileUploadSettings)
