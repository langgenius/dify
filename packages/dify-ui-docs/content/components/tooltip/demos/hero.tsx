import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

const actions = [
  { icon: 'i-ri-edit-line', label: 'Edit app info' },
  { icon: 'i-ri-file-copy-2-line', label: 'Duplicate' },
  { icon: 'i-ri-download-2-line', label: 'Export DSL' },
] as const

export function TooltipHeroDemo() {
  return (
    <div className="flex w-full max-w-108 flex-wrap items-center justify-between gap-3 rounded-xl border border-divider-subtle bg-components-panel-bg px-3.5 py-2.5">
      <div className="flex min-w-0 items-center gap-2.5">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-util-colors-blue-light-blue-light-500 text-text-primary-on-surface">
          <span aria-hidden="true" className="i-ri-chat-smile-2-line size-4" />
        </span>
        <div className="min-w-0">
          <p className="truncate system-sm-semibold text-text-primary">Customer support bot</p>
          <p className="system-2xs-medium-uppercase text-text-tertiary">Chatflow</p>
        </div>
      </div>
      <div className="flex items-center gap-0.5">
        {actions.map(({ icon, label }) => (
          <Tooltip key={label}>
            <TooltipTrigger
              render={
                <IconButton aria-label={label} size="lg">
                  <span aria-hidden="true" className={`${icon} size-4`} />
                </IconButton>
              }
            />
            <TooltipContent>{label}</TooltipContent>
          </Tooltip>
        ))}
        <Separator orientation="vertical" className="mx-1 h-4" />
        <Tooltip>
          <TooltipTrigger
            render={
              <IconButton aria-label="Delete" tone="destructive" size="lg">
                <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
              </IconButton>
            }
          />
          <TooltipContent>Delete</TooltipContent>
        </Tooltip>
      </div>
    </div>
  )
}
