import { Button } from '@langgenius/dify-ui/button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

const advancedOptions = [
  { name: 'Request timeout', value: '30 s' },
  { name: 'Max retries', value: '3' },
  { name: 'Retry interval', value: '1,000 ms' },
  { name: 'Follow redirects', value: 'Enabled' },
]

export function CollapsibleButtonTriggerDemo() {
  return (
    <Collapsible className="w-full max-w-80 items-start">
      <CollapsibleTrigger
        render={<Button variant="ghost" className="group active:bg-state-base-active" />}
      >
        Advanced options
        <span
          aria-hidden="true"
          className="i-ri-arrow-down-s-line size-4 transition-transform duration-150 ease-out group-data-panel-open:rotate-180 motion-reduce:transition-none"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel className="self-stretch">
        <dl className="flex flex-col gap-2 px-3.5 pt-2 pb-1 system-sm-regular">
          {advancedOptions.map((option) => (
            <div key={option.name} className="flex items-baseline justify-between gap-4">
              <dt className="text-text-tertiary">{option.name}</dt>
              <dd className="text-text-secondary tabular-nums">{option.value}</dd>
            </div>
          ))}
        </dl>
      </CollapsiblePanel>
    </Collapsible>
  )
}
