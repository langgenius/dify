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
  description: string
}

const nodes: NodeInfo[] = [
  {
    name: 'Knowledge retrieval',
    description: 'Searches the selected knowledge bases before the model generates an answer.',
  },
  {
    name: 'HTTP request',
    description: 'Calls an external endpoint with values from earlier nodes.',
  },
  {
    name: 'Code',
    description: 'Runs Python or JavaScript to transform variables between nodes.',
  },
]

export function PopoverMultipleTriggersDemo() {
  return (
    <Popover<NodeInfo>>
      {({ payload }) => (
        <React.Fragment>
          <div className="flex flex-wrap gap-2">
            {nodes.map((node) => (
              <PopoverTrigger<NodeInfo>
                key={node.name}
                payload={node}
                render={
                  <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
                }
              >
                {node.name}
              </PopoverTrigger>
            ))}
          </div>
          <PopoverContent className="flex w-72 flex-col gap-1 p-4">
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
