import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Toggle } from '@langgenius/dify-ui/toggle'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'

const formats = [
  { format: 'bold', label: 'Bold', icon: 'i-ri-bold', defaultPressed: true },
  { format: 'italic', label: 'Italic', icon: 'i-ri-italic', defaultPressed: false },
  {
    format: 'strikethrough',
    label: 'Strikethrough',
    icon: 'i-ri-strikethrough',
    defaultPressed: false,
  },
]

export function ToggleHeroDemo() {
  return (
    <div className="group w-full max-w-80 rounded-xl border border-divider-subtle bg-components-panel-bg">
      <div
        role="group"
        aria-label="Text formatting"
        className="flex items-center gap-0.5 border-b border-divider-subtle p-1.5"
      >
        {formats.map((item) => (
          <Tooltip key={item.format}>
            <TooltipTrigger
              render={
                <Toggle
                  defaultPressed={item.defaultPressed}
                  data-format={item.format}
                  className="data-pressed:bg-state-accent-active data-pressed:text-text-accent data-pressed:hover:bg-state-accent-active-alt"
                  render={
                    <IconButton size="lg" aria-label={item.label}>
                      <span aria-hidden="true" className={`${item.icon} size-4`} />
                    </IconButton>
                  }
                />
              }
            />
            <TooltipContent>{item.label}</TooltipContent>
          </Tooltip>
        ))}
      </div>
      <p className="p-3 system-sm-regular text-text-secondary group-has-[[data-format=bold][data-pressed]]:font-semibold group-has-[[data-format=italic][data-pressed]]:italic group-has-[[data-format=strikethrough][data-pressed]]:line-through">
        Retry the HTTP node up to three times before the workflow fails.
      </p>
    </div>
  )
}
