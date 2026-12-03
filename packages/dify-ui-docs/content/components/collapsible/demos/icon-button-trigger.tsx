import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'

export function CollapsibleIconButtonTriggerDemo() {
  return (
    <Collapsible className="w-80 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg p-3 shadow-xs">
      <div className="flex items-center gap-2">
        <span aria-hidden="true" className="i-ri-checkbox-circle-fill size-4 text-text-success" />
        <span className="flex-1 system-sm-medium text-text-secondary">Run #1842 succeeded</span>
        <CollapsibleTrigger
          render={
            <IconButton aria-label="Run details" className="group">
              <span
                aria-hidden="true"
                className="i-ri-arrow-down-s-line size-4 transition-transform duration-150 ease-out group-data-panel-open:rotate-180 motion-reduce:transition-none"
              />
            </IconButton>
          }
        />
      </div>
      <CollapsiblePanel>
        <dl className="grid grid-cols-3 gap-2 pt-3 system-xs-regular">
          <div className="flex flex-col gap-0.5">
            <dt className="text-text-tertiary">Duration</dt>
            <dd className="system-sm-medium text-text-secondary tabular-nums">3.2 s</dd>
          </div>
          <div className="flex flex-col gap-0.5">
            <dt className="text-text-tertiary">Tokens</dt>
            <dd className="system-sm-medium text-text-secondary tabular-nums">1,024</dd>
          </div>
          <div className="flex flex-col gap-0.5">
            <dt className="text-text-tertiary">Nodes</dt>
            <dd className="system-sm-medium text-text-secondary tabular-nums">4</dd>
          </div>
        </dl>
      </CollapsiblePanel>
    </Collapsible>
  )
}
