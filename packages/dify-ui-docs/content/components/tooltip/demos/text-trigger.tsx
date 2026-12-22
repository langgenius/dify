import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function TooltipTextTriggerDemo() {
  return (
    <Tooltip>
      <TooltipTrigger render={<Button variant="primary" />}>Publish</TooltipTrigger>
      <TooltipContent side="bottom">Last published 2 hours ago</TooltipContent>
    </Tooltip>
  )
}
