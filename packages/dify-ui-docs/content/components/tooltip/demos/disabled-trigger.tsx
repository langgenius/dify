import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function TooltipDisabledTriggerDemo() {
  return (
    <Tooltip>
      <TooltipTrigger render={<Button variant="primary" disabled focusableWhenDisabled />}>
        Publish
      </TooltipTrigger>
      <TooltipContent>Add at least one block before publishing</TooltipContent>
    </Tooltip>
  )
}
