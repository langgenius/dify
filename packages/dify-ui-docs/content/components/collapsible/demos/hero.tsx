import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

const retrySettings = [
  { name: 'Max retries', value: '3' },
  { name: 'Retry interval', value: '1,000 ms' },
  { name: 'On failure', value: 'Default value' },
]

export function CollapsibleHeroDemo() {
  return (
    <Collapsible defaultOpen className="w-full max-w-80">
      <CollapsibleTrigger className="flex min-h-9 w-full touch-manipulation items-center gap-1.5 rounded-lg px-2 py-1.5 text-start system-sm-semibold text-text-secondary transition-colors select-none hover:bg-state-base-hover hover:text-text-primary active:bg-state-base-active data-panel-open:text-text-primary pointer-coarse:min-h-11">
        <span
          aria-hidden="true"
          className="i-ri-arrow-down-s-line size-4 shrink-0 -rotate-90 text-text-tertiary transition-transform duration-150 ease-out in-data-panel-open:rotate-0 motion-reduce:transition-none rtl:rotate-90 rtl:in-data-panel-open:rotate-0"
        />
        Retry on failure
      </CollapsibleTrigger>
      <CollapsiblePanel>
        <dl className="flex flex-col gap-2 ps-7.5 pe-2 pt-1 pb-2 system-sm-regular">
          {retrySettings.map((setting) => (
            <div key={setting.name} className="flex items-baseline justify-between gap-4">
              <dt className="text-text-tertiary">{setting.name}</dt>
              <dd className="text-text-secondary tabular-nums">{setting.value}</dd>
            </div>
          ))}
        </dl>
      </CollapsiblePanel>
    </Collapsible>
  )
}
