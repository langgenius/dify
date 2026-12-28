import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function KbdTooltipDemo() {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton aria-label="Go to anything" size="lg" variant="secondary">
            <span aria-hidden="true" className="i-ri-search-line size-4" />
          </IconButton>
        }
      />
      <TooltipContent side="bottom" className="flex items-center gap-1">
        <span className="px-0.5">Go to anything</span>
        <KbdGroup>
          <Kbd>⌘</Kbd>
          <Kbd>K</Kbd>
        </KbdGroup>
      </TooltipContent>
    </Tooltip>
  )
}
