'use client'

import type * as React from 'react'
import type { ButtonProps } from '../button'
import type { DistributiveOmit } from '../internal/distributive-omit'
import { AlertDialog as BaseAlertDialog } from '@base-ui/react/alert-dialog'
import { Button } from '../button'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import {
  modalBackdropClassName,
  modalPopupAnimationClassName,
  modalStackClassName,
  modalSurfaceClassName,
  modalTitleClassName,
} from '../internal/overlay'
import { OverlayModalityProvider, useOverlayModality } from '../internal/overlay-modality'
import { resolveClassName } from '../internal/resolve-class-name'

const createAlertDialogHandle = BaseAlertDialog.createHandle

type AlertDialogActions = BaseAlertDialog.Root.Actions
type AlertDialogChangeEventReason = BaseAlertDialog.Root.ChangeEventReason
type AlertDialogChangeEventDetails = BaseAlertDialog.Root.ChangeEventDetails

type AlertDialogProps<Payload = unknown> = BaseAlertDialog.Root.Props<Payload>

/**
 * Groups all parts of a confirmation dialog that requires an explicit user response.
 * Doesn't render its own HTML element.
 *
 * Outside presses do not dismiss it; users close it with Escape, `AlertDialogCancelButton`, or
 * your confirm handler.
 *
 * Upstream: [Base UI Alert Dialog](https://base-ui.com/react/components/alert-dialog)
 */
function AlertDialog<Payload = unknown>(props: AlertDialogProps<Payload>) {
  return (
    <OverlayModalityProvider modal>
      <BaseAlertDialog.Root {...props} />
    </OverlayModalityProvider>
  )
}
type AlertDialogHandle<Payload = unknown> = BaseAlertDialog.Handle<Payload>
type AlertDialogTriggerProps<Payload = unknown> = BaseAlertDialog.Trigger.Props<Payload>

function AlertDialogTrigger<Payload = unknown>({
  className,
  ...props
}: AlertDialogTriggerProps<Payload>) {
  return (
    <BaseAlertDialog.Trigger
      className={(state) => cn(focusRingClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}
type AlertDialogBackdropProps = BaseAlertDialog.Backdrop.Props

function AlertDialogBackdrop({ className, forceRender, ...props }: AlertDialogBackdropProps) {
  const { nestedInNonModal } = useOverlayModality()

  return (
    <BaseAlertDialog.Backdrop
      forceRender={forceRender ?? nestedInNonModal}
      {...props}
      className={(state) => cn(modalBackdropClassName, resolveClassName(className, state))}
    />
  )
}

type AlertDialogContentProps = Omit<BaseAlertDialog.Popup.Props, 'children'> & {
  /**
   * The dialog content, rendered inside the popup.
   */
  children: React.ReactNode
  /**
   * Props for the backdrop rendered behind the popup.
   */
  backdropProps?: AlertDialogBackdropProps
}

/**
 * A centered modal alert dialog surface bundled with a portal and backdrop.
 * Renders a `<div>` element.
 */
function AlertDialogContent({
  children,
  className,
  backdropProps,
  ...props
}: AlertDialogContentProps) {
  return (
    <BaseAlertDialog.Portal>
      <AlertDialogBackdrop {...backdropProps} />
      <BaseAlertDialog.Popup
        className={(state) =>
          cn(
            'fixed top-1/2 left-1/2 flex max-h-[calc(100dvh-2rem)] w-120 max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-y-auto overscroll-none outline-hidden',
            modalSurfaceClassName,
            modalStackClassName,
            modalPopupAnimationClassName,
            resolveClassName(className, state),
          )
        }
        {...props}
      >
        {children}
      </BaseAlertDialog.Popup>
    </BaseAlertDialog.Portal>
  )
}

type AlertDialogHeaderProps = React.ComponentProps<'div'>

/**
 * The top section of the alert dialog that holds its title and description.
 * Renders a `<div>` element.
 */
function AlertDialogHeader({ className, ...props }: AlertDialogHeaderProps) {
  return <div className={cn('flex shrink-0 flex-col gap-2 px-6 pt-6 pb-4', className)} {...props} />
}

type AlertDialogTitleProps = BaseAlertDialog.Title.Props

function AlertDialogTitle({ className, ...props }: AlertDialogTitleProps) {
  return (
    <BaseAlertDialog.Title
      className={(state) => cn(modalTitleClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type AlertDialogDescriptionProps = BaseAlertDialog.Description.Props

function AlertDialogDescription({ className, ...props }: AlertDialogDescriptionProps) {
  return (
    <BaseAlertDialog.Description
      className={(state) =>
        cn(
          'system-md-regular wrap-break-word whitespace-pre-wrap text-text-secondary',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type AlertDialogBodyProps = React.ComponentProps<'div'>

/**
 * A section between the header and footer for additional alert dialog content.
 * Renders a `<div>` element.
 */
function AlertDialogBody({ className, ...props }: AlertDialogBodyProps) {
  return <div className={cn('px-6', className)} {...props} />
}

type AlertDialogFooterProps = React.ComponentProps<'div'> & {
  /**
   * The vertical padding of the footer; `'compact'` uses less.
   * @default 'default'
   */
  spacing?: 'default' | 'compact'
}

/**
 * The bottom section of the alert dialog that aligns its actions to the end.
 * Renders a `<div>` element.
 */
function AlertDialogFooter({ className, spacing = 'default', ...props }: AlertDialogFooterProps) {
  return (
    <div
      className={cn(
        'flex shrink-0 items-center justify-end gap-2 px-6',
        spacing === 'compact' ? 'py-4' : 'py-6',
        className,
      )}
      {...props}
    />
  )
}

type AlertDialogCancelButtonProps = ButtonProps

/**
 * A button that closes the alert dialog when activated.
 * Renders a `<button>` element.
 */
function AlertDialogCancelButton({
  children,
  className,
  ...buttonProps
}: AlertDialogCancelButtonProps) {
  return (
    <BaseAlertDialog.Close
      render={
        <Button
          className={(state) => cn('min-w-20', resolveClassName(className, state))}
          {...buttonProps}
        />
      }
    >
      {children}
    </BaseAlertDialog.Close>
  )
}

type AccentButtonVariant = 'secondary-accent' | 'ghost-accent'

type AlertDialogConfirmButtonProps = DistributiveOmit<ButtonProps, 'variant' | 'tone'> &
  (
    | {
        /**
         * The visual emphasis of the button.
         * The accent variants cannot be combined with `tone="destructive"`.
         * @default 'primary'
         */
        variant?: Exclude<ButtonProps['variant'], AccentButtonVariant>
        /**
         * Whether the button represents a destructive action.
         * @default 'destructive'
         */
        tone?: ButtonProps['tone']
      }
    | {
        variant: AccentButtonVariant
        tone?: 'default' | undefined
      }
  )

/**
 * A confirmation button defaulting to `variant="primary"` and `tone="destructive"` unless an
 * accent variant is specified.
 * Renders a `<button>` element.
 *
 * Does not close the dialog automatically; close it from your handler via `actionsRef`, a handle,
 * or controlled `open`.
 */
function AlertDialogConfirmButton(props: AlertDialogConfirmButtonProps) {
  const { className, ...rest } =
    props.variant === 'secondary-accent' || props.variant === 'ghost-accent'
      ? props
      : { ...props, variant: props.variant ?? 'primary', tone: props.tone ?? 'destructive' }

  return (
    <Button {...rest} className={(state) => cn('min-w-20', resolveClassName(className, state))} />
  )
}

export {
  AlertDialog,
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
  createAlertDialogHandle,
}

export type {
  AlertDialogActions,
  AlertDialogBodyProps,
  AlertDialogCancelButtonProps,
  AlertDialogChangeEventDetails,
  AlertDialogChangeEventReason,
  AlertDialogConfirmButtonProps,
  AlertDialogContentProps,
  AlertDialogDescriptionProps,
  AlertDialogFooterProps,
  AlertDialogHandle,
  AlertDialogHeaderProps,
  AlertDialogProps,
  AlertDialogTitleProps,
  AlertDialogTriggerProps,
}
