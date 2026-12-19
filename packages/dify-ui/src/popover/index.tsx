'use client'

import type * as React from 'react'
import { Popover as BasePopover } from '@base-ui/react/popover'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import {
  backdropPositionClassName,
  floatingPopupAnimationClassName,
  positionerClassName,
} from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Groups all parts of a floating popover anchored to a trigger.
 * Doesn't render its own HTML element.
 *
 * Pass `openOnHover` on `PopoverTrigger` to also reveal on hover while keeping click and keyboard
 * access.
 *
 * Upstream: [Base UI Popover](https://base-ui.com/react/components/popover)
 */
const Popover = BasePopover.Root
const PopoverArrow = BasePopover.Arrow
const PopoverPortal = BasePopover.Portal
const PopoverClose = BasePopover.Close
const PopoverTitle = BasePopover.Title
const PopoverDescription = BasePopover.Description
// Transition container for one popup shared by several triggers; unstyled passthrough.
const PopoverViewport = BasePopover.Viewport
const createPopoverHandle = BasePopover.createHandle

type PopoverActions = BasePopover.Root.Actions

type PopoverProps<Payload = unknown> = BasePopover.Root.Props<Payload>
type PopoverChangeEventReason = BasePopover.Root.ChangeEventReason
type PopoverChangeEventDetails = BasePopover.Root.ChangeEventDetails
type PopoverArrowProps = BasePopover.Arrow.Props
type PopoverPortalProps = BasePopover.Portal.Props
type PopoverHandle<Payload = unknown> = BasePopover.Handle<Payload>
type PopoverTriggerProps<Payload = unknown> = BasePopover.Trigger.Props<Payload>

function PopoverTrigger<Payload = unknown>({ className, ...props }: PopoverTriggerProps<Payload>) {
  return (
    <BasePopover.Trigger
      className={(state) => cn(focusRingClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}
type PopoverCloseProps = BasePopover.Close.Props
type PopoverTitleProps = BasePopover.Title.Props
type PopoverDescriptionProps = BasePopover.Description.Props
type PopoverViewportProps = BasePopover.Viewport.Props

type PopoverBackdropProps = BasePopover.Backdrop.Props

function PopoverBackdrop({ className, ...props }: PopoverBackdropProps) {
  return (
    <BasePopover.Backdrop
      className={(state) => cn(backdropPositionClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type PopoverPositionerProps = Omit<BasePopover.Positioner.Props, 'sideOffset'> & {
  /**
   * Distance between the anchor and the popup in pixels.
   * Also accepts a function that returns the distance.
   * @default 8
   */
  sideOffset?: BasePopover.Positioner.Props['sideOffset']
}

function PopoverPositioner({ className, sideOffset = 8, ...props }: PopoverPositionerProps) {
  return (
    <BasePopover.Positioner
      sideOffset={sideOffset}
      className={(state) => cn(positionerClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type PopoverPopupProps = BasePopover.Popup.Props

function PopoverPopup({ className, ...props }: PopoverPopupProps) {
  return (
    <BasePopover.Popup
      className={(state) =>
        cn(
          'max-w-(--available-width) outline-hidden focus:outline-hidden focus-visible:outline-hidden',
          floatingPopupAnimationClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type PopoverContentProps = Omit<PopoverPopupProps, 'children'> &
  Pick<PopoverPositionerProps, 'alignOffset' | 'side' | 'align' | 'sideOffset'> & {
    /**
     * The popover content.
     */
    children: React.ReactNode
  }

/**
 * A styled popover surface bundled with a portal and positioner.
 * Renders a `<div>` element.
 */
function PopoverContent({
  children,
  side,
  align,
  sideOffset,
  alignOffset,
  className,
  ...props
}: PopoverContentProps) {
  return (
    <PopoverPortal>
      <PopoverPositioner
        side={side}
        align={align}
        sideOffset={sideOffset}
        alignOffset={alignOffset}
      >
        <PopoverPopup
          className={(state) =>
            cn(
              'rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg',
              resolveClassName(className, state),
            )
          }
          {...props}
        >
          {children}
        </PopoverPopup>
      </PopoverPositioner>
    </PopoverPortal>
  )
}

export {
  createPopoverHandle,
  Popover,
  PopoverArrow,
  PopoverBackdrop,
  PopoverClose,
  PopoverContent,
  PopoverDescription,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverTitle,
  PopoverTrigger,
  PopoverViewport,
}
export type {
  PopoverActions,
  PopoverArrowProps,
  PopoverBackdropProps,
  PopoverChangeEventDetails,
  PopoverChangeEventReason,
  PopoverCloseProps,
  PopoverContentProps,
  PopoverDescriptionProps,
  PopoverHandle,
  PopoverPopupProps,
  PopoverPortalProps,
  PopoverPositionerProps,
  PopoverProps,
  PopoverTitleProps,
  PopoverTriggerProps,
  PopoverViewportProps,
}
