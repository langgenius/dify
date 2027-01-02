import { Button } from '@langgenius/dify-ui/button'
import {
  Popover,
  PopoverClose,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { TextLink } from '@langgenius/dify-ui/text-link'

export function PopoverHeroDemo() {
  return (
    <Popover>
      <PopoverTrigger
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        Service API
      </PopoverTrigger>
      <PopoverContent className="flex w-80 max-w-[calc(100vw-2rem)] flex-col gap-3 p-4">
        <div className="flex flex-col gap-1">
          <PopoverTitle className="system-md-semibold text-text-primary">Service API</PopoverTitle>
          <PopoverDescription className="system-xs-regular text-text-tertiary">
            Authenticate requests with a workspace secret key in the Authorization header.
          </PopoverDescription>
        </div>
        <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 border-t border-divider-subtle pt-3 system-xs-regular">
          <dt className="text-text-tertiary">Endpoint</dt>
          <dd className="truncate font-mono text-text-secondary">/v1/chat-messages</dd>
          <dt className="text-text-tertiary">Rate limit</dt>
          <dd className="text-text-secondary tabular-nums">60 requests / min</dd>
        </dl>
        <div className="flex items-center justify-between gap-2 pt-0.5">
          <TextLink href="https://docs.dify.ai" target="_blank" className="system-xs-medium">
            API reference
          </TextLink>
          <PopoverClose render={<Button size="sm" />}>Done</PopoverClose>
        </div>
      </PopoverContent>
    </Popover>
  )
}
