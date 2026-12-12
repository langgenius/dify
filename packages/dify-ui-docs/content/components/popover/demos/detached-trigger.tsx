import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  createPopoverHandle,
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import * as React from 'react'

const variables = [
  { name: 'OPENAI_API_BASE', value: 'https://api.openai.com/v1' },
  { name: 'SUPPORT_EMAIL', value: 'support@example.com' },
]

export function PopoverDetachedTriggerDemo() {
  const [handle] = React.useState(() => createPopoverHandle())
  const triggerId = React.useId()

  return (
    <React.Fragment>
      <div className="flex flex-wrap items-center justify-center gap-3">
        <Button onClick={() => handle.open(triggerId)}>Show variables</Button>
        <PopoverTrigger
          id={triggerId}
          handle={handle}
          render={
            <IconButton
              variant="secondary"
              size="lg"
              aria-label="Environment variables"
              className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover"
            >
              <span aria-hidden="true" className="i-ri-key-2-line size-4" />
            </IconButton>
          }
        />
      </div>
      <Popover handle={handle}>
        <PopoverContent className="flex w-72 max-w-[calc(100vw-2rem)] flex-col gap-3 p-4">
          <div className="flex flex-col gap-1">
            <PopoverTitle className="system-md-semibold text-text-primary">
              Environment variables
            </PopoverTitle>
            <PopoverDescription className="system-xs-regular text-text-tertiary">
              Values are shared by every node in this workflow.
            </PopoverDescription>
          </div>
          <dl className="flex flex-col divide-y divide-divider-subtle border-t border-divider-subtle">
            {variables.map((variable) => (
              <div
                key={variable.name}
                className="flex flex-col gap-0.5 py-2 first:pt-2.5 last:pb-0"
              >
                <dt className="font-mono system-xs-medium text-text-secondary">{variable.name}</dt>
                <dd className="truncate font-mono system-xs-regular text-text-tertiary">
                  {variable.value}
                </dd>
              </div>
            ))}
          </dl>
        </PopoverContent>
      </Popover>
    </React.Fragment>
  )
}
