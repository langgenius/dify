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
          <Button variant="ghost" className="data-popup-open:bg-components-button-ghost-bg-hover" />
        }
      >
        Used by 3 apps
      </PopoverTrigger>
      <PopoverContent className="flex w-72 flex-col gap-3 p-4">
        <div className="flex flex-col gap-1">
          <PopoverTitle className="system-md-semibold text-text-primary">
            Apps using this key
          </PopoverTitle>
          <PopoverDescription className="system-xs-regular text-text-tertiary">
            Revoking the key stops these apps from calling the model provider.
          </PopoverDescription>
        </div>
        <ul className="flex flex-col gap-2">
          {apps.map((app) => (
            <li key={app.name} className="flex flex-col">
              <span className="system-sm-medium text-text-secondary">{app.name}</span>
              <span className="system-xs-regular text-text-tertiary">{app.calls}</span>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}
