import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

const actions = [
  { label: 'Run this step', icon: 'i-ri-play-large-line' },
  { label: 'View logs', icon: 'i-ri-file-list-3-line' },
  { label: 'Duplicate node', icon: 'i-ri-file-copy-line' },
]

export function IconButtonHeroDemo() {
  return (
    <div className="flex w-80 flex-col rounded-2xl border border-components-panel-border bg-components-panel-bg shadow-lg shadow-shadow-shadow-5">
      <div className="flex items-center gap-1 px-4 pt-4 pb-1">
        <span className="me-1 flex size-6 shrink-0 items-center justify-center rounded-lg bg-util-colors-indigo-indigo-500">
          <span
            aria-hidden="true"
            className="i-ri-brain-2-line size-4 text-text-primary-on-surface"
          />
        </span>
        <p className="m-0 grow truncate system-xl-semibold text-text-primary">LLM</p>
        {actions.map((action) => (
          <Tooltip key={action.label}>
            <TooltipTrigger
              render={
                <IconButton aria-label={action.label}>
                  <span aria-hidden="true" className={`${action.icon} size-4`} />
                </IconButton>
              }
            />
            <TooltipContent>{action.label}</TooltipContent>
          </Tooltip>
        ))}
        <span aria-hidden="true" className="mx-1 h-3.5 w-px bg-divider-regular" />
        <IconButton aria-label="Close panel">
          <span aria-hidden="true" className="i-ri-close-line size-4" />
        </IconButton>
      </div>
      <p className="m-0 px-4 pb-4 system-xs-regular text-text-tertiary">
        Invokes the selected model with the prompt and context variables.
      </p>
    </div>
  )
}
