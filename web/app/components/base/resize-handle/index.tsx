import type { ComponentProps, PointerEvent } from 'react'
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
  /** Called with each new size while the user resizes. */
  onValueChange: (value: number) => void
  /** Called with the final size when a resize that changed it ends. */
  onValueCommitted: (value: number) => void
}

type Drag = {
  pointerId: number
  startPosition: number
  startValue: number
  value: number
  changed: boolean
}

export default function ResizeHandle({
  side,
  value,
  min,
  max,
  label,
  controls,
  onValueChange,
  onValueCommitted,
  className,
  children,
}: ResizeHandleProps) {
  const { t } = useTranslation(['common'])
  const horizontal = side === 'left' || side === 'right'
  const dragRef = useRef<Drag>(null)

  const getPosition = (event: PointerEvent) => (horizontal ? event.clientX : event.clientY)
  const endDrag = () => {
    const drag = dragRef.current
    dragRef.current = null
    if (drag?.changed) onValueCommitted(drag.value)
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
        const growsForward = side === 'right' || side === 'bottom'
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
        const next = getKeyboardResizeValue(event, { side, value, min, max })
        if (next === undefined) return
        event.preventDefault()
        event.stopPropagation()
        if (next === value) return
        onValueChange(next)
        onValueCommitted(next)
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
