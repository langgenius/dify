'use client'

import { Drawer as BaseDrawer } from '@base-ui/react/drawer'
import { cn } from '../cn'
import { focusRingClassName } from '../internal/focus'
import { backdropPositionClassName } from '../internal/overlay'
import {
  OverlayModalityProvider,
  SharedBackdropProvider,
  useOverlayModality,
} from '../internal/overlay-modality'
import { resolveClassName } from '../internal/resolve-class-name'

const DrawerProvider = BaseDrawer.Provider
const DrawerIndent = BaseDrawer.Indent
const DrawerIndentBackground = BaseDrawer.IndentBackground
const DrawerSwipeArea = BaseDrawer.SwipeArea
const DrawerPortal = BaseDrawer.Portal
const DrawerTitle = BaseDrawer.Title
const DrawerDescription = BaseDrawer.Description
/**
 * Closes the drawer when activated; unstyled so it can be composed via `render` with `Button` or
 * `IconButton`.
 * Renders a `<button>` element.
 */
const DrawerClose = BaseDrawer.Close
const DrawerVirtualKeyboardProvider = BaseDrawer.VirtualKeyboardProvider
const createDrawerHandle = BaseDrawer.createHandle

type DrawerActions = BaseDrawer.Root.Actions
type DrawerSnapPoint = BaseDrawer.Root.SnapPoint
type DrawerChangeEventReason = BaseDrawer.Root.ChangeEventReason
type DrawerChangeEventDetails = BaseDrawer.Root.ChangeEventDetails
type DrawerSnapPointChangeEventReason = BaseDrawer.Root.SnapPointChangeEventReason
type DrawerSnapPointChangeEventDetails = BaseDrawer.Root.SnapPointChangeEventDetails

type DrawerProps<Payload = unknown> = BaseDrawer.Root.Props<Payload>

/**
 * Groups all parts of a swipeable drawer or bottom sheet.
 * Doesn't render its own HTML element.
 *
 * Upstream: [Base UI Drawer](https://base-ui.com/react/components/drawer)
 */
function Drawer<Payload = unknown>(props: DrawerProps<Payload>) {
  return (
    <OverlayModalityProvider modal={props.modal}>
      <BaseDrawer.Root {...props} />
    </OverlayModalityProvider>
  )
}
type DrawerHandle<Payload = unknown> = BaseDrawer.Handle<Payload>
type DrawerProviderProps = BaseDrawer.Provider.Props
type DrawerIndentProps = BaseDrawer.Indent.Props
type DrawerIndentBackgroundProps = BaseDrawer.IndentBackground.Props
type DrawerTriggerProps<Payload = unknown> = BaseDrawer.Trigger.Props<Payload>

function DrawerTrigger<Payload = unknown>({ className, ...props }: DrawerTriggerProps<Payload>) {
  return (
    <BaseDrawer.Trigger
      className={(state) => cn(focusRingClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}
type DrawerSwipeAreaProps = BaseDrawer.SwipeArea.Props
type DrawerPortalProps = BaseDrawer.Portal.Props
type DrawerTitleProps = BaseDrawer.Title.Props
type DrawerDescriptionProps = BaseDrawer.Description.Props
type DrawerCloseProps = BaseDrawer.Close.Props
type DrawerVirtualKeyboardProviderProps = BaseDrawer.VirtualKeyboardProvider.Props

type DrawerBackdropProps = BaseDrawer.Backdrop.Props

function DrawerBackdrop({ className, forceRender, ...props }: DrawerBackdropProps) {
  const { needsBackdrop } = useOverlayModality()

  return (
    <BaseDrawer.Backdrop
      forceRender={forceRender ?? needsBackdrop}
      className={(state) =>
        cn(
          backdropPositionClassName,
          'bg-background-overlay opacity-[calc(1-var(--drawer-swipe-progress,0))]',
          'transition-opacity duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] data-ending-style:opacity-0 data-ending-style:duration-[calc(var(--drawer-swipe-strength,1)*300ms)] data-starting-style:opacity-0 data-swiping:duration-0',
          'motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out motion-reduce:data-ending-style:duration-150',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type DrawerViewportProps = BaseDrawer.Viewport.Props

function DrawerViewport({ className, ...props }: DrawerViewportProps) {
  const { modal } = useOverlayModality()

  return (
    <BaseDrawer.Viewport
      className={(state) =>
        cn(
          'fixed inset-0 touch-none overflow-hidden overscroll-contain outline-hidden',
          !modal && 'pointer-events-none',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

type DrawerPopupProps = BaseDrawer.Popup.Props

function DrawerPopup({ children, className, ...props }: DrawerPopupProps) {
  return (
    <BaseDrawer.Popup
      className={(state) =>
        cn(
          'pointer-events-auto fixed flex min-h-0 touch-none flex-col overflow-visible bg-components-panel-bg text-text-primary shadow-xl ring-[0.5px] ring-components-panel-border outline-hidden will-change-transform [--drawer-bleed:3rem]',
          // Overlaps the popup by 1px: edges that only touch let the backdrop through at fractional offsets.
          "before:pointer-events-none before:absolute before:bg-inherit before:content-['']",
          'transition-[transform,opacity,box-shadow] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] data-ending-style:shadow-none data-ending-style:duration-[calc(var(--drawer-swipe-strength,1)*300ms)] data-starting-style:shadow-none data-swiping:duration-0 data-swiping:select-none',
          'motion-reduce:transition-opacity motion-reduce:duration-150 motion-reduce:ease-out motion-reduce:data-ending-style:opacity-0 motion-reduce:data-ending-style:duration-150 motion-reduce:data-starting-style:opacity-0',
          'data-[swipe-direction=right]:inset-y-0 data-[swipe-direction=right]:right-0 data-[swipe-direction=right]:h-dvh data-[swipe-direction=right]:w-120 data-[swipe-direction=right]:max-w-[calc(100vw-2rem)] data-[swipe-direction=right]:transform-[translateX(var(--drawer-swipe-movement-x,0px))] data-[swipe-direction=right]:rounded-l-2xl data-[swipe-direction=right]:before:inset-y-0 data-[swipe-direction=right]:before:left-[calc(100%-1px)] data-[swipe-direction=right]:before:w-(--drawer-bleed)',
          'data-ending-style:data-[swipe-direction=right]:transform-[translateX(calc(100%+2px))] data-starting-style:data-[swipe-direction=right]:transform-[translateX(calc(100%+2px))] motion-reduce:data-ending-style:data-[swipe-direction=right]:transform-[translateX(0px)] motion-reduce:data-starting-style:data-[swipe-direction=right]:transform-[translateX(0px)]',
          'data-[swipe-direction=left]:inset-y-0 data-[swipe-direction=left]:left-0 data-[swipe-direction=left]:h-dvh data-[swipe-direction=left]:w-120 data-[swipe-direction=left]:max-w-[calc(100vw-2rem)] data-[swipe-direction=left]:transform-[translateX(var(--drawer-swipe-movement-x,0px))] data-[swipe-direction=left]:rounded-r-2xl data-[swipe-direction=left]:before:inset-y-0 data-[swipe-direction=left]:before:right-[calc(100%-1px)] data-[swipe-direction=left]:before:w-(--drawer-bleed)',
          'data-ending-style:data-[swipe-direction=left]:transform-[translateX(calc(-100%-2px))] data-starting-style:data-[swipe-direction=left]:transform-[translateX(calc(-100%-2px))] motion-reduce:data-ending-style:data-[swipe-direction=left]:transform-[translateX(0px)] motion-reduce:data-starting-style:data-[swipe-direction=left]:transform-[translateX(0px)]',
          'data-[swipe-direction=down]:inset-x-0 data-[swipe-direction=down]:bottom-0 data-[swipe-direction=down]:max-h-[calc(100dvh-2rem)] data-[swipe-direction=down]:w-full data-[swipe-direction=down]:transform-[translateY(calc(var(--drawer-snap-point-offset,0px)+var(--drawer-swipe-movement-y,0px)))] data-[swipe-direction=down]:rounded-t-2xl data-[swipe-direction=down]:pb-[env(safe-area-inset-bottom,0px)] data-[swipe-direction=down]:before:inset-x-0 data-[swipe-direction=down]:before:top-[calc(100%-1px)] data-[swipe-direction=down]:before:h-(--drawer-bleed)',
          'data-ending-style:data-[swipe-direction=down]:transform-[translateY(calc(100%+2px))] data-starting-style:data-[swipe-direction=down]:transform-[translateY(calc(100%+2px))] motion-reduce:data-ending-style:data-[swipe-direction=down]:transform-[translateY(var(--drawer-snap-point-offset,0px))] motion-reduce:data-starting-style:data-[swipe-direction=down]:transform-[translateY(var(--drawer-snap-point-offset,0px))]',
          'data-[swipe-direction=up]:inset-x-0 data-[swipe-direction=up]:top-0 data-[swipe-direction=up]:max-h-[calc(100dvh-2rem)] data-[swipe-direction=up]:w-full data-[swipe-direction=up]:transform-[translateY(var(--drawer-swipe-movement-y,0px))] data-[swipe-direction=up]:rounded-b-2xl data-[swipe-direction=up]:before:inset-x-0 data-[swipe-direction=up]:before:bottom-[calc(100%-1px)] data-[swipe-direction=up]:before:h-(--drawer-bleed)',
          'data-ending-style:data-[swipe-direction=up]:transform-[translateY(calc(-100%-2px))] data-starting-style:data-[swipe-direction=up]:transform-[translateY(calc(-100%-2px))] motion-reduce:data-ending-style:data-[swipe-direction=up]:transform-[translateY(0px)] motion-reduce:data-starting-style:data-[swipe-direction=up]:transform-[translateY(0px)]',
          resolveClassName(className, state),
        )
      }
      {...props}
    >
      <div className="relative flex min-h-0 flex-auto flex-col overflow-hidden rounded-[inherit]">
        <SharedBackdropProvider>{children}</SharedBackdropProvider>
      </div>
    </BaseDrawer.Popup>
  )
}

type DrawerContentProps = BaseDrawer.Content.Props

function DrawerContent({ className, ...props }: DrawerContentProps) {
  return (
    <BaseDrawer.Content
      className={(state) =>
        cn(
          'flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain',
          resolveClassName(className, state),
        )
      }
      {...props}
    />
  )
}

export {
  createDrawerHandle,
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerIndent,
  DrawerIndentBackground,
  DrawerPopup,
  DrawerPortal,
  DrawerProvider,
  DrawerSwipeArea,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
  DrawerVirtualKeyboardProvider,
}

export type {
  DrawerActions,
  DrawerBackdropProps,
  DrawerChangeEventDetails,
  DrawerChangeEventReason,
  DrawerCloseProps,
  DrawerContentProps,
  DrawerDescriptionProps,
  DrawerHandle,
  DrawerIndentBackgroundProps,
  DrawerIndentProps,
  DrawerPopupProps,
  DrawerPortalProps,
  DrawerProps,
  DrawerProviderProps,
  DrawerSnapPoint,
  DrawerSnapPointChangeEventDetails,
  DrawerSnapPointChangeEventReason,
  DrawerSwipeAreaProps,
  DrawerTitleProps,
  DrawerTriggerProps,
  DrawerViewportProps,
  DrawerVirtualKeyboardProviderProps,
}
