import { Button } from '@langgenius/dify-ui/button'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import * as React from 'react'

type NodeInfo = {
  name: string
  icon: string
  description: string
}

const nodes: NodeInfo[] = [
  {
    name: 'Knowledge retrieval',
    icon: 'i-ri-book-open-line',
    description: 'Searches the selected knowledge bases before the model generates an answer.',
  },
  {
    name: 'HTTP request',
    icon: 'i-ri-global-line',
    description: 'Calls an external endpoint with values from earlier nodes.',
  },
  {
    name: 'Code',
    icon: 'i-ri-code-s-slash-line',
    description: 'Runs Python or JavaScript to transform variables between nodes.',
  },
]

export function PopoverMultipleTriggersDemo() {
  return (
    <Popover<NodeInfo>>
      {({ payload }) => (
        <React.Fragment>
          <div className="flex w-full max-w-md flex-col gap-2.5 rounded-xl border border-divider-subtle bg-components-panel-bg p-4">
            <p className="system-xs-medium text-text-tertiary">Workflow blocks</p>
            <div className="flex flex-wrap gap-2">
              {nodes.map((node) => (
                <PopoverTrigger<NodeInfo>
                  key={node.name}
                  payload={node}
                  render={
                    <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
                  }
                >
                  <span aria-hidden="true" className={`${node.icon} size-4 text-text-tertiary`} />
                  {node.name}
                </PopoverTrigger>
              ))}
            </div>
          </div>
          <PopoverContent className="flex w-72 max-w-[calc(100vw-2rem)] flex-col gap-1.5 p-4">
            <PopoverTitle className="system-md-semibold text-text-primary">
              {payload?.name}
            </PopoverTitle>
            <PopoverDescription className="system-xs-regular text-text-tertiary">
              {payload?.description}
            </PopoverDescription>
          </PopoverContent>
        </React.Fragment>
      )}
    </Popover>
  )
}
