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
    <div className="w-full max-w-md overflow-hidden rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div className="flex items-center justify-between gap-2 border-b border-divider-subtle px-3.5 py-2">
        <span className="truncate system-xs-semibold text-text-secondary">
          Customer support workflow
        </span>
        <div className="flex shrink-0 items-center gap-1">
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
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 bg-background-section px-3.5 py-3">
        <p className="min-w-0 flex-1 system-xs-regular text-text-secondary">
          Store secrets once and reference them in any node.
        </p>
        <Button size="small" className="shrink-0" onClick={() => handle.open(triggerId)}>
          Show variables
        </Button>
      </div>
      <Popover handle={handle}>
        <PopoverContent
          align="end"
          className="flex w-72 max-w-[calc(100vw-2rem)] flex-col gap-3 p-4"
        >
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
    </div>
  )
}
