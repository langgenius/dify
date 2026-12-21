'use client'

import type * as React from 'react'
import { Dialog as BaseDialog } from '@base-ui/react/dialog'
import { cn } from '../cn'
import { IconButton } from '../icon-button'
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

const DialogPortal = BaseDialog.Portal
const DialogClose = BaseDialog.Close
const createDialogHandle = BaseDialog.createHandle

type DialogActions = BaseDialog.Root.Actions
type DialogChangeEventReason = BaseDialog.Root.ChangeEventReason
type DialogChangeEventDetails = BaseDialog.Root.ChangeEventDetails

type DialogProps<Payload = unknown> = BaseDialog.Root.Props<Payload>
type DialogHandle<Payload = unknown> = BaseDialog.Handle<Payload>
type DialogTriggerProps<Payload = unknown> = BaseDialog.Trigger.Props<Payload>

/**
 * Groups all parts of a modal dialog.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Dialog](https://base-ui.com/react/components/dialog)
 */
function Dialog<Payload = unknown>(props: DialogProps<Payload>) {
  return (
    <OverlayModalityProvider modal={props.modal}>
      <BaseDialog.Root {...props} />
    </OverlayModalityProvider>
  )
}

function DialogTrigger<Payload = unknown>({ className, ...props }: DialogTriggerProps<Payload>) {
  return (
    <BaseDialog.Trigger
      className={(state) => cn(focusRingClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}
type DialogTitleProps = BaseDialog.Title.Props

function DialogTitle({ className, ...props }: DialogTitleProps) {
  return (
    <BaseDialog.Title
      className={(state) => cn(modalTitleClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type DialogDescriptionProps = BaseDialog.Description.Props

function DialogDescription({ className, ...props }: DialogDescriptionProps) {
  return (
    <BaseDialog.Description
      className={(state) =>
        cn(
          'system-xs-regular wrap-break-word text-text-tertiary',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}
type DialogPortalProps = BaseDialog.Portal.Props
type DialogCloseProps = BaseDialog.Close.Props

type DialogBackdropProps = BaseDialog.Backdrop.Props

function DialogBackdrop({ className, forceRender, ...props }: DialogBackdropProps) {
  const { modal, nestedInNonModal } = useOverlayModality()

  return (
    <BaseDialog.Backdrop
      forceRender={forceRender ?? (modal && nestedInNonModal)}
      {...props}
      className={(state) => cn(modalBackdropClassName, resolveClassName(className, state))}
    />
  )
}

type DialogViewportProps = BaseDialog.Viewport.Props

function DialogViewport({ className, ...props }: DialogViewportProps) {
  return (
    <BaseDialog.Viewport
      className={(state) => cn('fixed inset-0', resolveClassName(className, state))}
      {...props}
    />
  )
}

type DialogPopupProps = BaseDialog.Popup.Props

function DialogPopup({ className, ...props }: DialogPopupProps) {
  return (
    <BaseDialog.Popup
      className={(state) => cn('relative outline-hidden', resolveClassName(className, state))}
      {...props}
    />
  )
}

type DialogContentProps = Omit<DialogPopupProps, 'children'> & {
  /**
   * The dialog content, rendered inside the popup.
   */
  children: React.ReactNode
  /**
   * Props for the backdrop rendered behind the popup.
   */
  backdropProps?: DialogBackdropProps
}

/**
 * A centered modal dialog surface bundled with a portal and backdrop.
 * Requires a modal `Dialog` root (`modal` omitted or `true`); compose `DialogPortal` and
 * `DialogPopup` for non-modal dialogs.
 * Renders a `<div>` element.
 */
function DialogContent({ children, className, backdropProps, ...props }: DialogContentProps) {
  const { modal } = useOverlayModality()

  if (!modal) {
    throw new Error(
      'DialogContent requires a modal Dialog. Compose DialogPortal and DialogPopup for non-modal dialogs.',
    )
  }

  return (
    <DialogPortal>
      <DialogBackdrop {...backdropProps} />
      <DialogPopup
        className={(state) =>
          cn(
            'fixed top-1/2 left-1/2 flex max-h-[calc(100dvh-2rem)] w-120 max-w-[calc(100vw-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-y-auto overscroll-none',
            modalSurfaceClassName,
            modalStackClassName,
            modalPopupAnimationClassName,
            resolveClassName(className, state),
          )
        }
        {...props}
      >
        {children}
      </DialogPopup>
    </DialogPortal>
  )
}

type DialogHeaderProps = React.ComponentProps<'div'>

/**
 * The top section of the dialog that holds its title and description, and reserves space for
 * a `DialogHeaderCloseButton` placed inside it.
 * Renders a `<div>` element.
 */
function DialogHeader({ className, ...props }: DialogHeaderProps) {
  return (
    <div
      className={cn(
        'relative flex shrink-0 flex-col gap-1 px-6 pt-6 pb-3 has-data-dify-dialog-header-close:min-h-13 has-data-dify-dialog-header-close:pe-14',
        className,
      )}
      {...props}
    />
  )
}

type DialogHeaderCloseButtonProps = Omit<DialogCloseProps, 'render' | 'children' | 'className'> & {
  /**
   * Names the close button for assistive technology.
   */
  'aria-label': string
}

/**
 * An icon close button positioned in the corner of `DialogHeader`, which reserves space for it
 * automatically.
 * Renders a `<button>` element.
 */
function DialogHeaderCloseButton({
  'aria-label': ariaLabel,
  ...props
}: DialogHeaderCloseButtonProps) {
  return (
    <BaseDialog.Close
      {...props}
      render={
        <IconButton
          data-dify-dialog-header-close=""
          aria-label={ariaLabel}
          size="lg"
          className="absolute inset-e-5 top-5"
        >
          <span aria-hidden className="i-dify-ui-ri-close-line size-4.5" />
        </IconButton>
      }
    />
  )
}

type DialogBodyProps = React.ComponentProps<'div'>

/**
 * The scrollable section between the dialog header and footer.
 * Renders a `<div>` element.
 */
function DialogBody({ className, ...props }: DialogBodyProps) {
  return (
    <div
      className={cn(
        'relative min-h-0 flex-1 overflow-x-hidden overflow-y-auto px-6 py-3',
        className,
      )}
      {...props}
    />
  )
}

type DialogFooterProps = React.ComponentProps<'div'>

/**
 * The bottom section of the dialog that aligns its actions to the end.
 * Renders a `<div>` element.
 */
function DialogFooter({ className, ...props }: DialogFooterProps) {
  return (
    <div
      className={cn('flex shrink-0 items-center justify-end gap-2 px-6 pt-5 pb-6', className)}
      {...props}
    />
  )
}

export {
  createDialogHandle,
  Dialog,
  DialogBackdrop,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
  DialogViewport,
}

export type {
  DialogActions,
  DialogBackdropProps,
  DialogBodyProps,
  DialogChangeEventDetails,
  DialogChangeEventReason,
  DialogCloseProps,
  DialogContentProps,
  DialogDescriptionProps,
  DialogFooterProps,
  DialogHandle,
  DialogHeaderCloseButtonProps,
  DialogHeaderProps,
  DialogPopupProps,
  DialogPortalProps,
  DialogProps,
  DialogTitleProps,
  DialogTriggerProps,
  DialogViewportProps,
}
