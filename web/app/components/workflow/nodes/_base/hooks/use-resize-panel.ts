import type { PointerEvent } from 'react'
import { useEffect, useEffectEvent, useRef } from 'react'

type UseResizePanelParams = {
  /** The panel edge that holds the handle. */
  side: 'left' | 'top'
  min: number
  max: number
  /** Called with every size the drag passes through. */
  onResize?: (size: number) => void
  /** Called once with the final size when a drag that moved the handle ends. */
  onResizeEnd: (size: number) => void
}

type Drag = {
  pointerId: number
  startPosition: number
  startSize: number
  size?: number
}

/** Resizes a panel by dragging its handle. The panel follows the pointer without rendering. */
export const useResizePanel = ({ side, min, max, onResize, onResizeEnd }: UseResizePanelParams) => {
  const containerRef = useRef<HTMLDivElement>(null)
  const dragRef = useRef<Drag>(null)
  const dimension = side === 'left' ? 'width' : 'height'

  const getPosition = (event: PointerEvent) => (side === 'left' ? event.clientX : event.clientY)

  const endDrag = () => {
    const size = dragRef.current?.size
    dragRef.current = null
    if (size !== undefined) onResizeEnd(size)
  }

  const endDragOnUnmount = useEffectEvent(endDrag)
  useEffect(() => () => endDragOnUnmount(), [])

  return {
    containerRef,
    handleProps: {
      onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
        const container = containerRef.current
        if (event.button !== 0 || dragRef.current || !container) return

        event.currentTarget.setPointerCapture(event.pointerId)
        dragRef.current = {
          pointerId: event.pointerId,
          startPosition: getPosition(event),
          startSize: container.getBoundingClientRect()[dimension],
        }
      },
      onPointerMove: (event: PointerEvent<HTMLDivElement>) => {
        const drag = dragRef.current
        const container = containerRef.current
        if (drag?.pointerId !== event.pointerId || !container) return

        const distance = drag.startPosition - getPosition(event)
        if (distance === 0 && drag.size === undefined) return

        drag.size = Math.round(Math.max(min, Math.min(drag.startSize + distance, max)))
        container.style[dimension] = `${drag.size}px`
        onResize?.(drag.size)
      },
      // Follows a release, a cancelled gesture, and any other way the drag can end.
      onLostPointerCapture: (event: PointerEvent<HTMLDivElement>) => {
        if (dragRef.current?.pointerId === event.pointerId) endDrag()
      },
    },
  }
}
