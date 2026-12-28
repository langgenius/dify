import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function TooltipShortcutDemo() {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <IconButton aria-label="Collapse sidebar" size="lg" variant="secondary">
            <span aria-hidden="true" className="i-ri-layout-left-2-line size-4" />
          </IconButton>
        }
      />
      <TooltipContent className="flex items-center gap-1">
        <span className="px-0.5">Collapse sidebar</span>
        <KbdGroup>
          <Kbd>⌘</Kbd>
          <Kbd>B</Kbd>
        </KbdGroup>
      </TooltipContent>
    </Tooltip>
  )
}
