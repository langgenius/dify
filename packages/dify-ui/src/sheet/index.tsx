'use client'

import type * as React from 'react'
import { Dialog as BaseDialog } from '@base-ui/react/dialog'
import { cn } from '../cn'
import { IconButton } from '../icon-button'
import { focusRingClassName } from '../internal/focus'
import { modalBackdropClassName, nestedDialogVeilClassName } from '../internal/overlay'
import {
  OverlayModalityProvider,
  SharedBackdropProvider,
  useOverlayModality,
} from '../internal/overlay-modality'
import { resolveClassName } from '../internal/resolve-class-name'

const SheetClose = BaseDialog.Close
const createSheetHandle = BaseDialog.createHandle

type SheetActions = BaseDialog.Root.Actions
type SheetChangeEventReason = BaseDialog.Root.ChangeEventReason
type SheetChangeEventDetails = BaseDialog.Root.ChangeEventDetails

type SheetProps<Payload = unknown> = BaseDialog.Root.Props<Payload>
type SheetHandle<Payload = unknown> = BaseDialog.Handle<Payload>
type SheetTriggerProps<Payload = unknown> = BaseDialog.Trigger.Props<Payload>
type SheetCloseProps = BaseDialog.Close.Props

/**
 * Groups all parts of a side panel that slides in from an edge of the viewport.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Dialog](https://base-ui.com/react/components/dialog)
 */
function Sheet<Payload = unknown>(props: SheetProps<Payload>) {
  return (
    <OverlayModalityProvider modal={props.modal}>
      <BaseDialog.Root {...props} />
    </OverlayModalityProvider>
  )
}

function SheetTrigger<Payload = unknown>({ className, ...props }: SheetTriggerProps<Payload>) {
  return (
    <BaseDialog.Trigger
      className={(state) => cn(focusRingClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type SheetContentProps = Omit<BaseDialog.Popup.Props, 'children'> & {
  /**
   * The sheet content, rendered inside the popup.
   */
  children: React.ReactNode
  /**
   * The edge of the viewport the sheet docks to and slides in from, following the writing
   * direction.
   * @default 'end'
   */
  side?: 'start' | 'end'
}

/**
 * A floating side panel bundled with a portal and, when the sheet is modal, a backdrop.
 * Renders a `<div>` element.
 */
function SheetContent({ children, className, side = 'end', ...props }: SheetContentProps) {
  const { modal, needsBackdrop } = useOverlayModality()

  return (
    <BaseDialog.Portal>
      {modal && (
        <BaseDialog.Backdrop
          forceRender={needsBackdrop}
          className={cn(
            modalBackdropClassName,
            'duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out',
          )}
        />
      )}
      <BaseDialog.Popup
        className={(state) =>
          cn(
            'group/sheet fixed inset-y-2 flex w-120 max-w-[calc(100%-1rem)] flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg text-text-primary shadow-xl outline-hidden data-modal:rounded-2xl',
            'data-[side=end]:inset-e-2 data-[side=start]:inset-s-2',
            'data-[side=end]:[--sheet-offset:calc(100%+0.5rem+2px)] data-[side=start]:[--sheet-offset:calc(-100%-0.5rem-2px)] rtl:data-[side=end]:[--sheet-offset:calc(-100%-0.5rem-2px)] rtl:data-[side=start]:[--sheet-offset:calc(100%+0.5rem+2px)]',
            'transition-[translate,box-shadow] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] data-ending-style:translate-x-(--sheet-offset) data-ending-style:shadow-none data-starting-style:translate-x-(--sheet-offset) data-starting-style:shadow-none',
            'motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out motion-reduce:data-ending-style:translate-x-0 motion-reduce:data-ending-style:opacity-0 motion-reduce:data-starting-style:translate-x-0 motion-reduce:data-starting-style:opacity-0',
            modal && nestedDialogVeilClassName,
            resolveClassName(className, state),
          )
        }
        {...props}
        data-side={side}
        data-modal={modal ? '' : undefined}
      >
        <SharedBackdropProvider>{children}</SharedBackdropProvider>
      </BaseDialog.Popup>
    </BaseDialog.Portal>
  )
}

type SheetTitleProps = BaseDialog.Title.Props

function SheetTitle({ className, ...props }: SheetTitleProps) {
  return (
    <BaseDialog.Title
      className={(state) =>
        cn(
          'system-xl-semibold wrap-break-word text-text-primary',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type SheetDescriptionProps = BaseDialog.Description.Props

function SheetDescription({ className, ...props }: SheetDescriptionProps) {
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

type SheetHeaderProps = React.ComponentProps<'div'>

/**
 * The top section of the sheet that holds its title and description, and reserves space for
 * a `SheetHeaderCloseButton` placed inside it.
 * Renders a `<div>` element.
 */
function SheetHeader({ className, ...props }: SheetHeaderProps) {
  return (
    <div
      className={cn(
        'relative flex shrink-0 flex-col gap-0.5 px-4 pt-3.5 pb-1 has-data-dify-sheet-header-close:min-h-10.5 has-data-dify-sheet-header-close:pe-11',
        className,
      )}
      {...props}
    />
  )
}

type SheetHeaderCloseButtonProps = Omit<SheetCloseProps, 'render' | 'children' | 'className'> & {
  /**
   * Names the close button for assistive technology.
   */
  'aria-label': string
}

/**
 * An icon close button positioned in the corner of `SheetHeader`, which reserves space for it
 * automatically.
 * Renders a `<button>` element.
 */
function SheetHeaderCloseButton({
  'aria-label': ariaLabel,
  ...props
}: SheetHeaderCloseButtonProps) {
  return (
    <BaseDialog.Close
      {...props}
      render={
        <IconButton
          data-dify-sheet-header-close=""
          aria-label={ariaLabel}
          size="lg"
          className="absolute inset-e-2.5 top-2.5"
        >
          <span aria-hidden className="i-dify-ui-ri-close-line size-4" />
        </IconButton>
      }
    />
  )
}

type SheetBodyProps = React.ComponentProps<'div'>

/**
 * The scrollable section between the sheet header and footer.
 * Renders a `<div>` element.
 */
function SheetBody({ className, ...props }: SheetBodyProps) {
  return (
    <div
      className={cn(
        'relative min-h-0 flex-1 scroll-pt-2 scroll-pb-4 overflow-x-hidden overflow-y-auto overscroll-contain px-4 pt-2 pb-4 group-has-data-dify-sheet-footer/sheet:scroll-pb-2 group-has-data-dify-sheet-footer/sheet:pb-2',
        className,
      )}
      {...props}
    />
  )
}

type SheetFooterProps = React.ComponentProps<'div'>

/**
 * The bottom section of the sheet that aligns its actions to the end.
 * Renders a `<div>` element.
 */
function SheetFooter({ className, ...props }: SheetFooterProps) {
  return (
    <div
      data-dify-sheet-footer=""
      className={cn('flex shrink-0 items-center justify-end gap-2 px-4 pt-2 pb-4', className)}
      {...props}
    />
  )
}

export {
  createSheetHandle,
  Sheet,
  SheetBody,
  SheetClose,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetHeaderCloseButton,
  SheetTitle,
  SheetTrigger,
}

export type {
  SheetActions,
  SheetBodyProps,
  SheetChangeEventDetails,
  SheetChangeEventReason,
  SheetCloseProps,
  SheetContentProps,
  SheetDescriptionProps,
  SheetFooterProps,
  SheetHandle,
  SheetHeaderCloseButtonProps,
  SheetHeaderProps,
  SheetProps,
  SheetTitleProps,
  SheetTriggerProps,
}
