import { Button } from '@langgenius/dify-ui/button'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'

export function CollapsibleButtonTriggerDemo() {
  return (
    <Collapsible className="w-80 items-start">
      <CollapsibleTrigger render={<Button variant="ghost" className="group gap-1" />}>
        Advanced options
        <span
          aria-hidden="true"
          className="i-ri-arrow-down-s-line size-4 transition-transform duration-150 ease-out group-data-panel-open:rotate-180 motion-reduce:transition-none"
        />
      </CollapsibleTrigger>
      <CollapsiblePanel className="self-stretch">
        <p className="px-3 pt-1 system-sm-regular text-text-tertiary">
          Set a request timeout and the number of retries before the node fails.
        </p>
      </CollapsiblePanel>
    </Collapsible>
  )
}
