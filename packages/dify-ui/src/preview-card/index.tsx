'use client'

import type * as React from 'react'
import { PreviewCard as BasePreviewCard } from '@base-ui/react/preview-card'
import { cn } from '../cn'
import { floatingPopupAnimationClassName, positionerClassName } from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

/**
 * Groups all parts of a hover- and focus-triggered preview card for a link.
 * Doesn't render its own HTML element.
 *
 * Keep the preview non-interactive and duplicate any essential content at the linked destination,
 * since touch and screen-reader users cannot reach it. Use `Popover` when opening the popup is
 * the trigger's purpose or when its content must be accessible across input modes.
 *
 * Upstream: [Base UI Preview Card](https://base-ui.com/react/components/preview-card)
 */
const PreviewCard = BasePreviewCard.Root
const PreviewCardPortal = BasePreviewCard.Portal
const PreviewCardTrigger = BasePreviewCard.Trigger
const PreviewCardViewport = BasePreviewCard.Viewport
const createPreviewCardHandle = BasePreviewCard.createHandle

type PreviewCardActions = BasePreviewCard.Root.Actions
type PreviewCardChangeEventReason = BasePreviewCard.Root.ChangeEventReason
type PreviewCardChangeEventDetails = BasePreviewCard.Root.ChangeEventDetails

type PreviewCardProps<Payload = unknown> = BasePreviewCard.Root.Props<Payload>
type PreviewCardHandle<Payload = unknown> = BasePreviewCard.Handle<Payload>
type PreviewCardTriggerProps<Payload = unknown> = BasePreviewCard.Trigger.Props<Payload>
type PreviewCardPortalProps = BasePreviewCard.Portal.Props
type PreviewCardViewportProps = BasePreviewCard.Viewport.Props

type PreviewCardPositionerProps = Omit<BasePreviewCard.Positioner.Props, 'sideOffset'> & {
  /**
   * Distance between the anchor and the popup in pixels.
   * Also accepts a function that returns the distance.
   * @default 8
   */
  sideOffset?: BasePreviewCard.Positioner.Props['sideOffset']
}

function PreviewCardPositioner({
  className,
  sideOffset = 8,
  ...props
}: PreviewCardPositionerProps) {
  return (
    <BasePreviewCard.Positioner
      sideOffset={sideOffset}
      className={(state) => cn(positionerClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type PreviewCardPopupProps = BasePreviewCard.Popup.Props

function PreviewCardPopup({ className, ...props }: PreviewCardPopupProps) {
  return (
    <BasePreviewCard.Popup
      className={(state) =>
        cn(
          'max-w-(--available-width)',
          floatingPopupAnimationClassName,
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type PreviewCardContentProps = Omit<PreviewCardPopupProps, 'children'> &
  Pick<PreviewCardPositionerProps, 'alignOffset' | 'side' | 'align' | 'sideOffset'> & {
    /**
     * The preview card content.
     */
    children: React.ReactNode
  }

/**
 * A styled preview card surface bundled with a portal and positioner.
 * Renders a `<div>` element.
 */
function PreviewCardContent({
  children,
  side,
  align,
  sideOffset,
  alignOffset,
  className,
  ...props
}: PreviewCardContentProps) {
  return (
    <PreviewCardPortal>
      <PreviewCardPositioner
        side={side}
        align={align}
        sideOffset={sideOffset}
        alignOffset={alignOffset}
      >
        <PreviewCardPopup
          className={(state) =>
            cn(
              'rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg',
              resolveClassName(className, state),
            )
          }
          {...props}
        >
          {children}
        </PreviewCardPopup>
      </PreviewCardPositioner>
    </PreviewCardPortal>
  )
}

export {
  createPreviewCardHandle,
  PreviewCard,
  PreviewCardContent,
  PreviewCardPopup,
  PreviewCardPortal,
  PreviewCardPositioner,
  PreviewCardTrigger,
  PreviewCardViewport,
}
export type {
  PreviewCardActions,
  PreviewCardChangeEventDetails,
  PreviewCardChangeEventReason,
  PreviewCardContentProps,
  PreviewCardHandle,
  PreviewCardPopupProps,
  PreviewCardPortalProps,
  PreviewCardPositionerProps,
  PreviewCardProps,
  PreviewCardTriggerProps,
  PreviewCardViewportProps,
}
