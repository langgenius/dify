import { Button } from '@langgenius/dify-ui/button'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'

const apps = [
  { name: 'Customer support bot', calls: '12.4k calls this month' },
  { name: 'Contract review workflow', calls: '3.1k calls this month' },
  { name: 'Internal search', calls: '860 calls this month' },
]

export function PopoverOpenOnHoverDemo() {
  return (
    <Popover>
      <PopoverTrigger
        openOnHover
        delay={300}
        render={
          <Button className="data-popup-open:bg-components-button-secondary-bg-hover data-popup-open:inset-ring-components-button-secondary-border-hover" />
        }
      >
        <span aria-hidden="true" className="i-ri-key-2-line size-4 text-text-tertiary" />
        Used by 3 apps
      </PopoverTrigger>
      <PopoverContent className="flex w-72 max-w-[calc(100vw-2rem)] flex-col gap-3 p-4">
        <div className="flex flex-col gap-1">
          <PopoverTitle className="system-md-semibold text-text-primary">
            Apps using this key
          </PopoverTitle>
          <PopoverDescription className="system-xs-regular text-text-tertiary">
            Revoking the key stops these apps from calling the model provider.
          </PopoverDescription>
        </div>
        <ul className="flex flex-col divide-y divide-divider-subtle border-t border-divider-subtle">
          {apps.map((app) => (
            <li key={app.name} className="flex flex-col gap-0.5 py-2 first:pt-2.5 last:pb-0">
              <span className="system-sm-medium text-text-secondary">{app.name}</span>
              <span className="system-xs-regular text-text-tertiary tabular-nums">{app.calls}</span>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}
