import { Button } from '@langgenius/dify-ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function ButtonDisabledDemo() {
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Button disabled>Save draft</Button>
      <Tooltip>
        <TooltipTrigger render={<Button variant="primary" disabled focusableWhenDisabled />}>
          Publish
        </TooltipTrigger>
        <TooltipContent>Add at least one node before publishing</TooltipContent>
      </Tooltip>
    </div>
  )
}
