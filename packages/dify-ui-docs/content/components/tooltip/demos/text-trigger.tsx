import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function TooltipTextTriggerDemo() {
  return (
    <div className="flex w-full max-w-88 flex-wrap items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-4 py-3">
      <div className="min-w-0">
        <p className="system-sm-semibold text-text-primary">Draft</p>
        <p className="system-xs-regular text-text-tertiary">Auto-saved 2 min ago</p>
      </div>
      <Tooltip>
        <TooltipTrigger render={<Button variant="primary" />}>Publish</TooltipTrigger>
        <TooltipContent side="bottom">Last published 2 hours ago</TooltipContent>
      </Tooltip>
    </div>
  )
}
