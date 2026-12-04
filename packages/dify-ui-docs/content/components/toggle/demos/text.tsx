import { Button } from '@langgenius/dify-ui/button'
import { Toggle } from '@langgenius/dify-ui/toggle'

export function ToggleTextDemo() {
  return (
    <Toggle
      defaultPressed
      className="group data-pressed:bg-state-accent-active data-pressed:text-text-accent data-pressed:hover:bg-state-accent-active-alt"
      render={<Button size="small" variant="tertiary" />}
    >
      <span
        aria-hidden="true"
        className="group-not-data-pressed:i-ri-pushpin-line group-not-data-pressed:size-3.5 group-data-pressed:i-ri-pushpin-fill group-data-pressed:size-3.5"
      />
      Pin to sidebar
    </Toggle>
  )
}
