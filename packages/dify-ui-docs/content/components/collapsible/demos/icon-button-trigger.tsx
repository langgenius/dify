import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'

export function CollapsibleIconButtonTriggerDemo() {
  return (
    <Collapsible className="w-full max-w-80">
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className="i-ri-checkbox-circle-fill size-4 shrink-0 text-text-success"
        />
        <span className="min-w-0 flex-1 truncate system-sm-medium text-text-primary">
          Run #1842 succeeded
        </span>
        <CollapsibleTrigger
          render={
            <IconButton
              aria-label="Run details"
              className="group shrink-0 active:bg-state-base-active"
            >
              <span
                aria-hidden="true"
                className="i-ri-arrow-down-s-line size-4 transition-transform duration-150 ease-out group-data-panel-open:rotate-180 motion-reduce:transition-none"
              />
            </IconButton>
          }
        />
      </div>
      <CollapsiblePanel>
        <div className="pt-2.5">
          <dl className="grid grid-cols-3 gap-3 border-t border-divider-subtle pt-3 system-xs-regular">
            <div className="flex min-w-0 flex-col gap-0.5">
              <dt className="text-text-tertiary">Duration</dt>
              <dd className="system-sm-medium text-text-secondary tabular-nums">3.2 s</dd>
            </div>
            <div className="flex min-w-0 flex-col gap-0.5">
              <dt className="text-text-tertiary">Tokens</dt>
              <dd className="system-sm-medium text-text-secondary tabular-nums">1,024</dd>
            </div>
            <div className="flex min-w-0 flex-col gap-0.5">
              <dt className="text-text-tertiary">Nodes</dt>
              <dd className="system-sm-medium text-text-secondary tabular-nums">4</dd>
            </div>
          </dl>
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}
