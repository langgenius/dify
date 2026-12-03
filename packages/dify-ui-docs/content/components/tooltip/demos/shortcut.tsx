import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

export function TooltipShortcutDemo() {
  return (
    <div className="flex w-full max-w-64 items-center justify-between gap-2 rounded-xl border border-divider-subtle bg-components-panel-bg px-3 py-2">
      <div className="flex min-w-0 items-center gap-2">
        <span className="flex size-6 shrink-0 items-center justify-center rounded-md bg-background-section text-text-secondary">
          <span aria-hidden="true" className="i-ri-apps-2-line size-3.5" />
        </span>
        <span className="truncate system-sm-semibold text-text-primary">Studio</span>
      </div>
      <Tooltip>
        <TooltipTrigger
          render={
            <IconButton aria-label="Collapse sidebar" size="lg">
              <span aria-hidden="true" className="i-ri-layout-left-2-line size-4" />
            </IconButton>
          }
        />
        <TooltipContent side="right" className="flex items-center gap-1">
          <span className="px-0.5">Collapse sidebar</span>
          <KbdGroup>
            <Kbd>⌘</Kbd>
            <Kbd>B</Kbd>
          </KbdGroup>
        </TooltipContent>
      </Tooltip>
    </div>
  )
}
