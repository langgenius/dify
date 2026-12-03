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
    <div className="flex flex-col items-start gap-4">
      <p className="flex flex-wrap items-center gap-2 system-sm-regular text-text-secondary">
        Store secrets once and reference them in any node.
        <Button size="small" onClick={() => handle.open(triggerId)}>
          Show variables
        </Button>
      </p>
      <div className="flex items-center gap-1 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg p-1">
        <IconButton aria-label="Run history">
          <span aria-hidden="true" className="i-ri-history-line size-4" />
        </IconButton>
        <PopoverTrigger
          id={triggerId}
          handle={handle}
          render={
            <IconButton
              aria-label="Environment variables"
              className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden="true" className="i-ri-key-2-line size-4" />
            </IconButton>
          }
        />
      </div>
      <Popover handle={handle}>
        <PopoverContent align="start" className="flex w-72 flex-col gap-3 p-4">
          <div className="flex flex-col gap-1">
            <PopoverTitle className="system-md-semibold text-text-primary">
              Environment variables
            </PopoverTitle>
            <PopoverDescription className="system-xs-regular text-text-tertiary">
              Values are shared by every node in this workflow.
            </PopoverDescription>
          </div>
          <dl className="flex flex-col gap-2">
            {variables.map((variable) => (
              <div key={variable.name} className="flex flex-col">
                <dt className="system-xs-medium text-text-secondary">{variable.name}</dt>
                <dd className="truncate system-xs-regular text-text-tertiary">{variable.value}</dd>
              </div>
            ))}
          </dl>
        </PopoverContent>
      </Popover>
    </div>
  )
}
