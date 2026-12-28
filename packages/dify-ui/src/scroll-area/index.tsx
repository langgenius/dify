'use client'

import { ScrollArea as BaseScrollArea } from '@base-ui/react/scroll-area'
import { cn } from '../cn'
import { resolveClassName } from '../internal/resolve-class-name'

type ScrollAreaProps = BaseScrollArea.Root.Props

const scrollAreaRootClassName = cn(
  'isolate',
  'after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-[inherit] after:border-0 after:border-solid after:border-transparent after:content-[""]',
  'has-[>.peer:focus-visible]:after:border-2 has-[>.peer:focus-visible]:after:border-state-accent-solid',
)

/**
 * Groups a scrollable viewport with custom overlay scrollbars.
 * Renders a `<div>` element.
 *
 * `ScrollAreaViewport` owns scroll refs, events, and focus; use inline `style` to override Base
 * UI's inline `overflow` on Viewport or `minWidth` on Content.
 *
 * Upstream: [Base UI Scroll Area](https://base-ui.com/react/components/scroll-area)
 */
function ScrollArea({ className, ...props }: ScrollAreaProps) {
  return (
    <BaseScrollArea.Root
      {...props}
      className={(state) => cn(scrollAreaRootClassName, resolveClassName(className, state))}
    />
  )
}

const ScrollAreaContent = BaseScrollArea.Content
type ScrollAreaContentProps = BaseScrollArea.Content.Props

const scrollAreaScrollbarClassName = cn(
  'group/scrollbar pointer-events-none flex p-1 opacity-0 transition-opacity duration-150 motion-reduce:transition-none',
  'data-hovering:pointer-events-auto data-hovering:opacity-100',
  'data-scrolling:pointer-events-auto data-scrolling:opacity-100 data-scrolling:duration-0',
  'peer-focus-visible:pointer-events-auto peer-focus-visible:opacity-100',
  'data-[orientation=vertical]:w-3 data-[orientation=vertical]:justify-center',
  'data-[orientation=horizontal]:h-3 data-[orientation=horizontal]:items-center',
)

const scrollAreaThumbClassName = cn(
  'relative shrink-0 rounded-sm bg-state-base-handle transition-[background-color] duration-150 motion-reduce:transition-none',
  'before:absolute before:-inset-1 before:content-[""]',
  'data-[orientation=vertical]:w-1',
  'data-[orientation=horizontal]:h-1',
  'group-hover/scrollbar:bg-state-base-handle-hover',
  'group-active/scrollbar:bg-state-base-handle-hover',
  'active:bg-state-base-handle-hover',
)

type ScrollAreaViewportProps = BaseScrollArea.Viewport.Props

function ScrollAreaViewport({ className, ...props }: ScrollAreaViewportProps) {
  return (
    <BaseScrollArea.Viewport
      {...props}
      className={(state) =>
        cn(
          'peer isolate size-full rounded-[inherit] outline-none',
          resolveClassName(className, state),
        )
      }
    />
  )
}

type ScrollAreaScrollbarProps = BaseScrollArea.Scrollbar.Props

/**
 * Overlay scrollbar track that reveals while hovering the scroll area, scrolling, or keyboard-focusing the viewport.
 * Renders a `<div>` element.
 */
function ScrollAreaScrollbar({ className, ...props }: ScrollAreaScrollbarProps) {
  return (
    <BaseScrollArea.Scrollbar
      {...props}
      className={(state) => cn(scrollAreaScrollbarClassName, resolveClassName(className, state))}
    />
  )
}

type ScrollAreaThumbProps = BaseScrollArea.Thumb.Props

function ScrollAreaThumb({ className, ...props }: ScrollAreaThumbProps) {
  return (
    <BaseScrollArea.Thumb
      className={(state) => cn(scrollAreaThumbClassName, resolveClassName(className, state))}
      {...props}
    />
  )
}

type ScrollAreaCornerProps = BaseScrollArea.Corner.Props

function ScrollAreaCorner({ className, ...props }: ScrollAreaCornerProps) {
  return (
    <BaseScrollArea.Corner
      className={(state) => cn('bg-transparent', resolveClassName(className, state))}
      {...props}
    />
  )
}

export {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaCorner,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
}

export type {
  ScrollAreaContentProps,
  ScrollAreaCornerProps,
  ScrollAreaProps,
  ScrollAreaScrollbarProps,
  ScrollAreaThumbProps,
  ScrollAreaViewportProps,
}
