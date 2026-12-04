import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@langgenius/dify-ui/tooltip'

const actions = [
  { label: 'Run this step', icon: 'i-ri-play-large-line' },
  { label: 'View logs', icon: 'i-ri-file-list-3-line' },
  { label: 'Duplicate node', icon: 'i-ri-file-copy-line' },
] as const

export function IconButtonHeroDemo() {
  return (
    <TooltipProvider>
      <div className="flex items-center gap-1">
        {actions.map(({ label, icon }) => (
          <Tooltip key={label}>
            <TooltipTrigger
              render={
                <IconButton aria-label={label}>
                  <span aria-hidden="true" className={`${icon} size-4`} />
                </IconButton>
              }
            />
            <TooltipContent>{label}</TooltipContent>
          </Tooltip>
        ))}
        <Separator orientation="vertical" className="mx-1 h-4" />
        <IconButton aria-label="Close">
          <span aria-hidden="true" className="i-ri-close-line size-4" />
        </IconButton>
      </div>
    </TooltipProvider>
  )
}
