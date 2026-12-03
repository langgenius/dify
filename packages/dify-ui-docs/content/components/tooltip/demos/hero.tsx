import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

const actions = [
  { icon: 'i-ri-edit-line', label: 'Edit app info' },
  { icon: 'i-ri-file-copy-2-line', label: 'Duplicate' },
  { icon: 'i-ri-download-2-line', label: 'Export DSL' },
  { icon: 'i-ri-delete-bin-line', label: 'Delete' },
] as const

export function TooltipHeroDemo() {
  return (
    <div className="flex items-center gap-1">
      {actions.map(({ icon, label }) => (
        <Tooltip key={label}>
          <TooltipTrigger
            render={
              <IconButton aria-label={label} size="lg">
                <span aria-hidden className={`${icon} size-4`} />
              </IconButton>
            }
          />
          <TooltipContent>{label}</TooltipContent>
        </Tooltip>
      ))}
    </div>
  )
}
