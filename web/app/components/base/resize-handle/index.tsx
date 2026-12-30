import type { ComponentProps, PointerEvent, RefObject } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useEffect, useEffectEvent, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { getKeyboardResizeValue } from './keyboard'

type ResizeHandleProps = Pick<ComponentProps<'div'>, 'className' | 'children'> & {
  side: 'left' | 'right' | 'top' | 'bottom'
  value: number
  min: number
  max: number
  label: string
  controls: string
  /** The panel being resized. It follows the pointer during a drag. */
  panelRef: RefObject<HTMLElement | null>
  /** Called with a size to keep: on each key press, and once when a drag ends. */
  onResize: (value: number) => void
  /** Called with each size a drag passes through, then with undefined when it ends. */
  onDragSizeChange?: (value: number | undefined) => void
}

type Drag = {
  pointerId: number
  startPosition: number
  startSize: number
  size?: number
}

export default function ResizeHandle({
  side,
  value,
  min,
  max,
  label,
  controls,
  panelRef,
  onResize,
  onDragSizeChange,
  className,
  children,
}: ResizeHandleProps) {
  const { t } = useTranslation(['common'])
  const horizontal = side === 'left' || side === 'right'
  const dimension = horizontal ? 'width' : 'height'
  const dragRef = useRef<Drag>(null)

  const getPosition = (event: PointerEvent) => (horizontal ? event.clientX : event.clientY)
  const showSize = (size: number) => {
    const shown = Math.round(Math.max(min, Math.min(size, max)))
    if (panelRef.current) panelRef.current.style[dimension] = `${shown}px`
    return shown
  }
  const endDrag = () => {
    const size = dragRef.current?.size
    dragRef.current = null
    if (size === undefined) return

    // The limits can change after the last move.
    showSize(size)
    onResize(size)
    onDragSizeChange?.(undefined)
  }

  // A handle removed during a drag gets no lostpointercapture.
  const endDragOnUnmount = useEffectEvent(endDrag)
  useEffect(() => () => endDragOnUnmount(), [])

  return (
    <div
      role="separator"
      tabIndex={0}
      aria-label={label}
      aria-controls={controls}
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
        const panel = panelRef.current
        if (event.button !== 0 || dragRef.current || !panel) return

        event.currentTarget.setPointerCapture(event.pointerId)
        dragRef.current = {
          pointerId: event.pointerId,
          startPosition: getPosition(event),
          startSize: panel.getBoundingClientRect()[dimension],
        }
      }}
      onPointerMove={(event) => {
        const drag = dragRef.current
        if (drag?.pointerId !== event.pointerId) return

        const moved = getPosition(event) - drag.startPosition
        if (moved === 0 && drag.size === undefined) return

        const growsForward = side === 'right' || side === 'bottom'
        drag.size = showSize(drag.startSize + (growsForward ? moved : -moved))
        onDragSizeChange?.(drag.size)
      }}
      // Follows a release and a cancelled gesture.
      onLostPointerCapture={(event) => {
        if (dragRef.current?.pointerId === event.pointerId) endDrag()
      }}
      onKeyDown={(event) => {
        const next = getKeyboardResizeValue(event, { side, value, min, max })
        if (next === undefined) return
        event.preventDefault()
        event.stopPropagation()
        onResize(next)
      }}
      className={cn(
        'group/resize touch-none rounded-sm select-none focus-visible:bg-state-accent-solid focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        className,
      )}
    >
      {children}
    </div>
  )
}
