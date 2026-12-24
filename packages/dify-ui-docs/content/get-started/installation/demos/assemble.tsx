import { Button } from '@langgenius/dify-ui/button'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'

export function AssembleDemo() {
  return (
    <Popover>
      <PopoverTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        <span aria-hidden="true" className="i-ri-notification-3-line size-4" />
        Notifications
      </PopoverTrigger>
      <PopoverContent className="flex w-72 flex-col gap-1 p-4">
        <PopoverTitle className="system-md-semibold text-text-primary">Notifications</PopoverTitle>
        <PopoverDescription className="system-sm-regular text-text-tertiary">
          The Customer Support app finished publishing. Its API now serves version 3.
        </PopoverDescription>
      </PopoverContent>
    </Popover>
  )
}
