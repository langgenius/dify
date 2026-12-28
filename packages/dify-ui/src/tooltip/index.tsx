'use client'

import type * as React from 'react'
import { Tooltip as BaseTooltip } from '@base-ui/react/tooltip'
import { cn } from '../cn'
import { hintPopupClassName, positionerClassName } from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

const TooltipProvider = BaseTooltip.Provider
/**
 * Groups a trigger and floating tooltip popup.
 * Doesn't render its own HTML element.
 *
 * Wrap the application in `TooltipProvider` to share open and close delays across tooltips.
 *
 * Upstream: [Base UI Tooltip](https://base-ui.com/react/components/tooltip)
 */
const Tooltip = BaseTooltip.Root
const TooltipTrigger = BaseTooltip.Trigger

type TooltipProviderProps = BaseTooltip.Provider.Props
type TooltipActions = BaseTooltip.Root.Actions
type TooltipChangeEventReason = BaseTooltip.Root.ChangeEventReason
type TooltipChangeEventDetails = BaseTooltip.Root.ChangeEventDetails

type TooltipProps<Payload = unknown> = BaseTooltip.Root.Props<Payload>
type TooltipTriggerProps<Payload = unknown> = BaseTooltip.Trigger.Props<Payload>

type TooltipContentProps = Omit<BaseTooltip.Popup.Props, 'children'> &
  Pick<BaseTooltip.Positioner.Props, 'side' | 'align' | 'alignOffset'> & {
    /**
     * Distance between the anchor and the popup in pixels.
     * Also accepts a function that returns the distance.
     * @default 8
     */
    sideOffset?: BaseTooltip.Positioner.Props['sideOffset']
    /**
     * The tooltip content.
     */
    children: React.ReactNode
  }

/**
 * A styled tooltip popup bundled with a portal and positioner.
 * Renders a `<div>` element.
 */
function TooltipContent({
  children,
  side,
  align,
  sideOffset = 8,
  alignOffset,
  className,
  ...props
}: TooltipContentProps) {
  return (
    <BaseTooltip.Portal>
      <BaseTooltip.Positioner
        side={side}
        align={align}
        sideOffset={sideOffset}
        alignOffset={alignOffset}
        className={positionerClassName}
      >
        <BaseTooltip.Popup
          className={(state) => cn(hintPopupClassName, resolveClassName(className, state))}
          {...props}
        >
          {children}
        </BaseTooltip.Popup>
      </BaseTooltip.Positioner>
    </BaseTooltip.Portal>
  )
}

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger }

export type {
  TooltipActions,
  TooltipChangeEventDetails,
  TooltipChangeEventReason,
  TooltipContentProps,
  TooltipProps,
  TooltipProviderProps,
  TooltipTriggerProps,
}
