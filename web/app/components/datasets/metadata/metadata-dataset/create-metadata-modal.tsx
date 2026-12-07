'use client'
import type { ReactNode } from 'react'
import type { Props as CreateContentProps } from './create-content'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { isValidElement } from 'react'
import { CreateContent } from './create-content'

type Props = Readonly<{
  open: boolean
  setOpen: (open: boolean) => void
  trigger: ReactNode
  popupLeft?: number
}> &
  CreateContentProps

export function CreateMetadataModal({
  open,
  setOpen,
  trigger,
  popupLeft = 20,
  ...createContentProps
}: Props) {
  const triggerElement = isValidElement(trigger) ? (
    trigger
  ) : (
    <button type="button">{trigger}</button>
  )

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={triggerElement} />
      <PopoverContent
        side="left"
        align="start"
        sideOffset={popupLeft}
        alignOffset={-38}
        className="w-[320px]"
      >
        <CreateContent
          {...createContentProps}
          onClose={() => setOpen(false)}
          onBack={() => setOpen(false)}
        />
      </PopoverContent>
    </Popover>
  )
}
