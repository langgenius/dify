'use client'

import type * as React from 'react'
import { Popover as BasePopover } from '@base-ui/react/popover'
import { cn } from '../cn'
import { iconButtonVariants } from '../icon-button'
import { hintPopupClassName, positionerClassName } from '../internal/overlay'
import { resolveClassName } from '../internal/resolve-class-name'

const iconClassNames = {
  question: 'i-ri-question-line',
  information: 'i-ri-information-line',
  warning: 'i-ri-error-warning-line',
} as const

const sizeClassNames = {
  sm: { trigger: 'size-3 before:-inset-1.5', icon: 'size-3' },
  md: { trigger: 'size-4 before:-inset-1', icon: 'size-3.5' },
  lg: { trigger: 'size-4 before:-inset-1', icon: 'size-4' },
} as const

/**
 * Groups an icon button trigger and an accessible explanation popover.
 * Doesn't render its own HTML element.
 *
 * Opens on hover, click, touch, or keyboard activation and supports interactive content such as
 * links.
 *
 * Upstream: [Base UI Popover](https://base-ui.com/react/components/popover)
 */
const Infotip = BasePopover.Root
const InfotipTitle = BasePopover.Title
type InfotipActions = BasePopover.Root.Actions
type InfotipChangeEventReason = BasePopover.Root.ChangeEventReason
type InfotipChangeEventDetails = BasePopover.Root.ChangeEventDetails

type InfotipProps<Payload = unknown> = BasePopover.Root.Props<Payload>
type InfotipTitleProps = BasePopover.Title.Props

type InfotipTriggerProps<Payload = unknown> = Omit<
  BasePopover.Trigger.Props<Payload>,
  | 'children'
  | 'render'
  | 'nativeButton'
  | 'aria-label'
  | 'aria-labelledby'
  | 'openOnHover'
  | 'closeDelay'
> &
  (
    | {
        /**
         * Names the trigger for assistive technology.
         * Pass either this or `aria-labelledby`.
         */
        'aria-label': string
        'aria-labelledby'?: never
      }
    | {
        'aria-label'?: never
        /**
         * Identifies the element that names the trigger.
         * Pass either this or `aria-label`.
         */
        'aria-labelledby': string
      }
  ) & {
    /**
     * The icon shown in the trigger.
     * @default 'question'
     */
    iconVariant?: keyof typeof iconClassNames
    /**
     * The size of the trigger and its icon.
     * @default 'md'
     */
    size?: keyof typeof sizeClassNames
    /**
     * Whether the infotip also opens when the trigger is hovered.
     * @default true
     */
    openOnHover?: BasePopover.Trigger.Props<Payload>['openOnHover']
    /**
     * How long to wait before closing an infotip that was opened on hover, in milliseconds.
     * @default 200
     */
    closeDelay?: BasePopover.Trigger.Props<Payload>['closeDelay']
  }

/**
 * An icon button that opens the infotip on hover or click and stops click propagation; requires
 * `aria-label` or `aria-labelledby`.
 * Renders a `<button>` element.
 */
function InfotipTrigger<Payload = unknown>({
  className,
  iconVariant = 'question',
  size = 'md',
  openOnHover = true,
  delay = 300,
  closeDelay = 200,
  onClick,
  ...props
}: InfotipTriggerProps<Payload>) {
  return (
    <BasePopover.Trigger
      {...props}
      openOnHover={openOnHover}
      delay={delay}
      closeDelay={closeDelay}
      onClick={(event) => {
        event.stopPropagation()
        onClick?.(event)
      }}
      className={(state) =>
        cn(
          iconButtonVariants({ variant: null, size: 'xs' }),
          sizeClassNames[size].trigger,
          'relative shrink-0 border-0 bg-transparent text-text-quaternary outline-hidden before:absolute hover:text-text-tertiary',
          resolveClassName(className, state),
        )
      }
    >
      <span aria-hidden className={cn(iconClassNames[iconVariant], sizeClassNames[size].icon)} />
    </BasePopover.Trigger>
  )
}

type InfotipContentProps = Omit<BasePopover.Popup.Props, 'children'> &
  Pick<BasePopover.Positioner.Props, 'align' | 'alignOffset'> & {
    /**
     * Which side of the trigger to place the popup against.
     * May automatically change to avoid collisions.
     * @default 'top'
     */
    side?: BasePopover.Positioner.Props['side']
    /**
     * Distance between the anchor and the popup in pixels.
     * Also accepts a function that returns the distance.
     * @default 8
     */
    sideOffset?: BasePopover.Positioner.Props['sideOffset']
    /**
     * The explanation content.
     */
    children: React.ReactNode
  }

function InfotipContent({
  side = 'top',
  align,
  sideOffset = 8,
  alignOffset,
  className,
  ...props
}: InfotipContentProps) {
  return (
    <BasePopover.Portal>
      <BasePopover.Positioner
        side={side}
        align={align}
        sideOffset={sideOffset}
        alignOffset={alignOffset}
        className={positionerClassName}
      >
        <BasePopover.Popup
          {...props}
          className={(state) =>
            cn(hintPopupClassName, 'outline-hidden', resolveClassName(className, state))
          }
        />
      </BasePopover.Positioner>
    </BasePopover.Portal>
  )
}

export { Infotip, InfotipContent, InfotipTitle, InfotipTrigger }
export type {
  InfotipActions,
  InfotipChangeEventDetails,
  InfotipChangeEventReason,
  InfotipContentProps,
  InfotipProps,
  InfotipTitleProps,
  InfotipTriggerProps,
}
