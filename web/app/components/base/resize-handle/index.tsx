import type { PointerEvent } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { useEffect, useEffectEvent, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { getKeyboardResizeValue } from './keyboard'

type Side = 'inline-start' | 'inline-end' | 'top' | 'bottom'

type ResizeHandleProps = {
  /** The edge of the panel that moves. The handle places itself on that edge. */
  side: Side
  /** The size the panel has now, in pixels. */
  value: number
  min: number
  max: number
  /** Called with each new size while the user resizes. */
  onValueChange: (value: number) => void
  /** Called once with the final size when a resize that changed it ends. Save preferences here. */
  onValueCommitted?: (value: number) => void
  /** Names the panel being resized. */
  'aria-label': string
  /** The id of the panel being resized. */
  'aria-controls': string
}

type Drag = {
  pointerId: number
  startPosition: number
  startValue: number
  value: number
  changed: boolean
}

// The line sits just outside the panel. The area around it reaches further into the panel than out
// of it, so it stays off the scrollbar of a panel next to it.
const sideClassNames = {
  'inline-start':
    'inset-y-0 -inset-s-1 w-2.5 cursor-col-resize pointer-coarse:w-6 before:inset-y-0 before:inset-s-px before:w-0.5 after:inset-s-px after:top-1/2 after:h-10 after:w-0.5 after:-translate-y-1/2',
  'inline-end':
    'inset-y-0 -inset-e-1 w-2.5 cursor-col-resize pointer-coarse:w-6 before:inset-y-0 before:inset-e-px before:w-0.5 after:inset-e-px after:top-1/2 after:h-10 after:w-0.5 after:-translate-y-1/2',
  top: 'inset-x-0 -top-1 h-2.5 cursor-row-resize pointer-coarse:h-6 before:inset-x-0 before:top-px before:h-0.5 after:inset-x-0 after:top-px after:mx-auto after:h-0.5 after:w-10',
  bottom:
    'inset-x-0 -bottom-1 h-2.5 cursor-row-resize pointer-coarse:h-6 before:inset-x-0 before:bottom-px before:h-0.5 after:inset-x-0 after:bottom-px after:mx-auto after:h-0.5 after:w-10',
} satisfies Record<Side, string>

/**
 * Resizes a panel by dragging one of its edges or with the keyboard.
 *
 * Render it last inside the positioned element that has the panel's size, so its area lies over the
 * content without a z-index. The owner holds the size, keeps it between `min` and `max`, and applies
 * it without a transition so the edge follows the pointer.
 */
export function ResizeHandle({
  side,
  value,
  min,
  max,
  onValueChange,
  onValueCommitted,
  ...ariaProps
}: ResizeHandleProps) {
  const { t } = useTranslation(['common'])
  const direction = useDirection()
  const dragRef = useRef<Drag>(null)
  const horizontal = side === 'inline-start' || side === 'inline-end'
  const physicalSide = horizontal
    ? (side === 'inline-start') === (direction === 'ltr')
      ? 'left'
      : 'right'
    : side

  const getPosition = (event: PointerEvent) => (horizontal ? event.clientX : event.clientY)
  const endDrag = () => {
    const drag = dragRef.current
    dragRef.current = null
    if (drag?.changed) onValueCommitted?.(drag.value)
  }
  // A handle removed during a drag gets no lostpointercapture.
  const endDragOnUnmount = useEffectEvent(endDrag)
  useEffect(() => () => endDragOnUnmount(), [])

  return (
    <div
      {...ariaProps}
      role="separator"
      tabIndex={0}
      aria-orientation={horizontal ? 'vertical' : 'horizontal'}
      aria-valuemin={min}
      aria-valuemax={Math.max(min, max)}
      aria-valuenow={value}
      aria-valuetext={
        horizontal
          ? t(($) => $['resize.width'], { width: Math.round(value) })
          : t(($) => $['resize.height'], { height: Math.round(value) })
      }
      onPointerDown={(event) => {
        if (event.button !== 0 || dragRef.current) return

        event.currentTarget.setPointerCapture(event.pointerId)
        dragRef.current = {
          pointerId: event.pointerId,
          startPosition: getPosition(event),
          startValue: value,
          // Measured limits can be fractional, while a drag reports whole pixels.
          value: Math.round(value),
          changed: false,
        }
      }}
      onPointerMove={(event) => {
        const drag = dragRef.current
        if (drag?.pointerId !== event.pointerId) return

        const moved = getPosition(event) - drag.startPosition
        const growsForward = physicalSide === 'right' || physicalSide === 'bottom'
        const next = Math.round(
          Math.max(min, Math.min(drag.startValue + (growsForward ? moved : -moved), max)),
        )
        if (next === drag.value) return

        drag.value = next
        drag.changed = true
        onValueChange(next)
      }}
      // Follows a release and a cancelled gesture.
      onLostPointerCapture={(event) => {
        if (dragRef.current?.pointerId === event.pointerId) endDrag()
      }}
      onKeyDown={(event) => {
        const next = getKeyboardResizeValue(event, { side: physicalSide, value, min, max })
        if (next === undefined) return
        event.preventDefault()
        event.stopPropagation()
        if (next === value) return
        onValueChange(next)
        onValueCommitted?.(next)
      }}
      className={cn(
        'absolute touch-none outline-hidden select-none',
        // The full edge while it is pointed at or dragged.
        'before:absolute before:rounded-full before:bg-state-accent-solid before:opacity-0 hover:before:opacity-100 active:before:opacity-100',
        // The grip, which carries the focus ring.
        'after:absolute after:rounded-full after:bg-state-base-handle after:outline-offset-2 after:outline-state-accent-solid hover:after:bg-transparent focus-visible:after:outline-2 focus-visible:after:outline-solid active:after:bg-transparent',
        sideClassNames[side],
      )}
    />
  )
}
