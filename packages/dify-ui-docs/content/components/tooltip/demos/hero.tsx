import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@langgenius/dify-ui/tooltip'

const actions = [
  { icon: 'i-ri-edit-line', label: 'Edit app info' },
  { icon: 'i-ri-file-copy-2-line', label: 'Duplicate' },
  { icon: 'i-ri-download-2-line', label: 'Export DSL' },
] as const

export function TooltipHeroDemo() {
  return (
    <TooltipProvider>
      <div className="flex items-center gap-1.5">
        {actions.map(({ icon, label }) => (
          <Tooltip key={label}>
            <TooltipTrigger
              render={
                <IconButton aria-label={label} size="lg" variant="secondary">
                  <span aria-hidden="true" className={`${icon} size-4`} />
                </IconButton>
              }
            />
            <TooltipContent>{label}</TooltipContent>
          </Tooltip>
        ))}
        <Separator orientation="vertical" className="mx-0.5 h-4" />
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton aria-label="Delete" size="lg" variant="secondary" tone="destructive">
                <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
              </IconButton>
            }
          />
          <TooltipContent>Delete</TooltipContent>
        </Tooltip>
      </div>
    </TooltipProvider>
  )
}
