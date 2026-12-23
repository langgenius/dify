'use client'

import { Dialog as BaseDialog } from '@base-ui/react/dialog'
import { useOpenChangeComplete } from '@base-ui/react/internals/useOpenChangeComplete'
import * as React from 'react'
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
import { useRender } from '../use-render'

const SheetClose = BaseDialog.Close
const createSheetHandle = BaseDialog.createHandle

type SheetActions = BaseDialog.Root.Actions
type SheetChangeEventReason = BaseDialog.Root.ChangeEventReason
type SheetChangeEventDetails = BaseDialog.Root.ChangeEventDetails

type SheetProps<Payload = unknown> = BaseDialog.Root.Props<Payload>
type SheetHandle<Payload = unknown> = BaseDialog.Handle<Payload>
type SheetTriggerProps<Payload = unknown> = BaseDialog.Trigger.Props<Payload>
type SheetCloseProps = BaseDialog.Close.Props

type SheetSide = 'start' | 'end'

type SheetFront = {
  id: string
  side: SheetSide
  /** Width of the frontmost sheet in the stack. */
  width: number
  /** Number of sheets stacked on top. */
  depth: number
}

type SetSheetFront = React.Dispatch<React.SetStateAction<SheetFront | null>>

type SheetStackDispatch = {
  setFront: SetSheetFront
  setParentFront: SetSheetFront | undefined
}

const SheetStackDispatchContext = React.createContext<SheetStackDispatch | null>(null)
const SheetStackFrontContext = React.createContext<SheetFront | null>(null)

function SheetStackProvider({ children }: { children: React.ReactNode }) {
  const parent = React.use(SheetStackDispatchContext)
  const { needsBackdrop } = useOverlayModality()
  const [front, setFront] = React.useState<SheetFront | null>(null)
  // A sheet with its own backdrop covers the one below along with the page, so it starts a new stack.
  const setParentFront = needsBackdrop ? undefined : parent?.setFront
  const dispatch = React.useMemo(() => ({ setFront, setParentFront }), [setParentFront])

  return (
    <SheetStackDispatchContext value={dispatch}>
      <SheetStackFrontContext value={front}>{children}</SheetStackFrontContext>
    </SheetStackDispatchContext>
  )
}

type UseSheetStackItemParameters = {
  contentRef: React.RefObject<HTMLElement | null>
  open: boolean
  popupRef: React.RefObject<HTMLElement | null>
  side: SheetSide
}

/** Reports the sheet to the one below it and follows the frontmost sheet stacked on top of it. */
function useSheetStackItem({ contentRef, open, popupRef, side }: UseSheetStackItemParameters) {
  const id = React.useId()
  const setParentFront = React.use(SheetStackDispatchContext)?.setParentFront
  const stackFront = React.use(SheetStackFrontContext)
  const front = open && stackFront?.side === side ? stackFront : null
  const covered = front !== null
  // The sheet's own widths, kept from being covered until its popup is back to that width.
  const [ownWidth, setOwnWidth] = React.useState<{ popup: number; content: number } | null>(null)

  React.useLayoutEffect(() => {
    const popup = popupRef.current
    const content = contentRef.current
    if (!covered || !popup || !content) return
    setOwnWidth(
      (current) =>
        current ?? {
          popup: popup.offsetWidth,
          // Keeps the fraction that `offsetWidth` rounds away, which would wrap text that just fits.
          content: Number.parseFloat(getComputedStyle(content).width),
        },
    )
  }, [contentRef, covered, popupRef])

  useOpenChangeComplete({
    enabled: ownWidth !== null && !covered,
    open: false,
    ref: popupRef,
    onComplete: () => setOwnWidth(null),
  })

  const width = front?.width ?? ownWidth?.popup
  const depth = front ? front.depth + 1 : 1

  React.useLayoutEffect(() => {
    const popup = popupRef.current
    if (!open || !popup || !setParentFront) return undefined

    const report = (nextWidth: number) =>
      setParentFront((current) =>
        current?.id === id &&
        current.side === side &&
        current.width === nextWidth &&
        current.depth === depth
          ? current
          : { id, side, width: nextWidth, depth },
      )
    const clear = () => setParentFront((current) => (current?.id === id ? null : current))

    if (width !== undefined) {
      report(width)
      return clear
    }

    report(popup.offsetWidth)
    const resizeObserver = new ResizeObserver(() => report(popup.offsetWidth))
    resizeObserver.observe(popup)
    return () => {
      resizeObserver.disconnect()
      clear()
    }
  }, [depth, id, open, popupRef, setParentFront, side, width])

  return { contentWidth: ownWidth?.content, front: ownWidth && front }
}

/**
 * Groups all parts of a side panel that slides in from an edge of the viewport.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Dialog](https://base-ui.com/react/components/dialog)
 */
function Sheet<Payload = unknown>(props: SheetProps<Payload>) {
  return (
    <OverlayModalityProvider modal={props.modal}>
      <SheetStackProvider>
        <BaseDialog.Root {...props} />
      </SheetStackProvider>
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

type SheetStackItemProps = {
  children: React.ReactNode
  popupProps: React.ComponentProps<'div'>
  render: BaseDialog.Popup.Props['render']
  side: SheetSide
  state: BaseDialog.Popup.State
}

function SheetStackItem({ children, popupProps, render, side, state }: SheetStackItemProps) {
  const popupRef = React.useRef<HTMLDivElement>(null)
  const contentRef = React.useRef<HTMLDivElement>(null)
  const { contentWidth, front } = useSheetStackItem({
    contentRef,
    open: state.open,
    popupRef,
    side,
  })

  return useRender({
    render: typeof render === 'function' ? (props) => render(props, state) : render,
    ref: popupRef,
    props: {
      ...popupProps,
      'data-stacked': front ? '' : undefined,
      'data-resizing': contentWidth === undefined ? undefined : '',
      style: front
        ? {
            ...popupProps.style,
            '--sheet-frontmost-width': `${front.width}px`,
            '--sheet-depth': front.depth,
          }
        : popupProps.style,
      children: (
        <div
          ref={contentRef}
          className="relative flex min-h-0 flex-1 flex-col"
          style={{ width: contentWidth }}
        >
          {children}
        </div>
      ),
    },
  })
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
  side?: SheetSide
}

/**
 * A floating side panel bundled with a portal and, when the sheet is modal, a backdrop.
 * Renders a `<div>` element.
 */
function SheetContent({ children, className, render, side = 'end', ...props }: SheetContentProps) {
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
            'group/sheet fixed inset-y-2 flex w-120 max-w-[calc(100%-1rem)] flex-col overflow-clip rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg text-text-primary shadow-xl outline-hidden data-modal:rounded-2xl',
            'data-[side=end]:inset-e-2 data-[side=start]:inset-s-2',
            'data-[side=end]:[--sheet-direction:1] data-[side=start]:[--sheet-direction:-1] rtl:data-[side=end]:[--sheet-direction:-1] rtl:data-[side=start]:[--sheet-direction:1]',
            '[--sheet-offset:calc(var(--sheet-direction)*(100%+0.5rem+2px))]',
            'transition-[translate,scale,box-shadow] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] data-ending-style:translate-x-(--sheet-offset) data-ending-style:shadow-none data-starting-style:translate-x-(--sheet-offset) data-starting-style:shadow-none',
            // Stays within the 1rem gutter of a sheet scaled down twice, so no content shows at its edge.
            // Two steps always fit beside the frontmost sheet, even when it fills the viewport.
            '[--sheet-step:min(0.875rem,(100vw-var(--sheet-frontmost-width)-0.5rem)/2)]',
            'data-stacked:w-(--sheet-frontmost-width) data-stacked:translate-x-[calc(var(--sheet-direction)*var(--sheet-step)*var(--sheet-depth)*-1)] data-stacked:scale-[calc(1-0.05*var(--sheet-depth))]',
            'origin-[calc(50%-50%*var(--sheet-direction))]',
            'data-resizing:data-[side=start]:items-end motion-safe:data-resizing:transition-[translate,scale,width,box-shadow]',
            'motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out motion-reduce:data-ending-style:translate-x-0 motion-reduce:data-ending-style:opacity-0 motion-reduce:data-starting-style:translate-x-0 motion-reduce:data-starting-style:opacity-0',
            modal && nestedDialogVeilClassName,
            resolveClassName(className, state),
          )
        }
        {...props}
        data-side={side}
        data-modal={modal ? '' : undefined}
        render={(popupProps, state) => (
          <SheetStackItem popupProps={popupProps} render={render} side={side} state={state}>
            <SharedBackdropProvider>{children}</SharedBackdropProvider>
          </SheetStackItem>
        )}
      />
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
