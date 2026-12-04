import { Button } from '@langgenius/dify-ui/button'
import * as React from 'react'

export function ButtonVariantsDemo() {
  const defaultId = React.useId()
  const accentId = React.useId()
  const destructiveId = React.useId()

  return (
    <div className="flex flex-col gap-4">
      <div role="group" aria-labelledby={defaultId} className="flex flex-col gap-2">
        <span id={defaultId} className="system-xs-medium text-text-tertiary">
          Default
        </span>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary">Primary</Button>
          <Button variant="secondary">Secondary</Button>
          <Button variant="tertiary">Tertiary</Button>
          <Button variant="ghost">Ghost</Button>
        </div>
      </div>

      <div role="group" aria-labelledby={accentId} className="flex flex-col gap-2">
        <span id={accentId} className="system-xs-medium text-text-tertiary">
          Accent
        </span>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary-accent">Secondary accent</Button>
          <Button variant="ghost-accent">Ghost accent</Button>
        </div>
      </div>

      <div role="group" aria-labelledby={destructiveId} className="flex flex-col gap-2">
        <span id={destructiveId} className="system-xs-medium text-text-tertiary">
          Destructive
        </span>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" tone="destructive">
            Primary
          </Button>
          <Button variant="secondary" tone="destructive">
            Secondary
          </Button>
          <Button variant="tertiary" tone="destructive">
            Tertiary
          </Button>
          <Button variant="ghost" tone="destructive">
            Ghost
          </Button>
        </div>
      </div>
    </div>
  )
}
