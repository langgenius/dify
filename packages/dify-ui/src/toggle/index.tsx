'use client'

import { Toggle as BaseToggle } from '@base-ui/react/toggle'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import { resolveClassName } from '../internal/resolve-class-name'

type ToggleProps<Value extends string = string> = BaseToggle.Props<Value>
type ToggleChangeEventReason = BaseToggle.ChangeEventReason
type ToggleChangeEventDetails = BaseToggle.ChangeEventDetails

/**
 * A two-state toggle button that exposes `data-pressed` for styling.
 * Renders a `<button>` element.
 *
 * Carries only focus-ring styles; compose with `Button` or `IconButton` via `render`.
 *
 * Upstream: [Base UI Toggle](https://base-ui.com/react/components/toggle)
 */
function Toggle<Value extends string = string>({ className, ...props }: ToggleProps<Value>) {
  return (
    <BaseToggle<Value>
      className={(state) => cn(focusRingClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

export { Toggle }

export type { ToggleChangeEventDetails, ToggleChangeEventReason, ToggleProps }
