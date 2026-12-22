import type { ReactNode } from 'react'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { memo, useCallback, useRef, useState } from 'react'
import SchematicOverviewContent from './schematic-overview-content'

type SchematicOverviewEntryProps = {
  children: ReactNode
}

const CLICK_DRAG_THRESHOLD_PX = 4

/**
 * Self-contained entry wrapper mounted around the bottom-right MiniMap.
 * - Quick click on the MiniMap (without dragging) opens the grid schematic modal.
 * - Dragging or wheel-zooming on the MiniMap continues to pan/zoom normally.
 */
const SchematicOverviewEntry = ({ children }: SchematicOverviewEntryProps) => {
  const [open, setOpen] = useState(false)
  const pointerDownPosRef = useRef<{ x: number; y: number } | null>(null)

  const handleClose = useCallback(() => {
    setOpen(false)
  }, [])

  const handleMiniMapPointerDownCapture = useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      if (event.button !== 0) return
      pointerDownPosRef.current = { x: event.clientX, y: event.clientY }
    },
    [],
  )

  const handleMiniMapPointerUpCapture = useCallback((event: React.PointerEvent<HTMLDivElement>) => {
    const start = pointerDownPosRef.current
    pointerDownPosRef.current = null
    if (!start) return

    const distance = Math.hypot(event.clientX - start.x, event.clientY - start.y)
    if (distance <= CLICK_DRAG_THRESHOLD_PX) setOpen(true)
  }, [])

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <div
        data-testid="schematic-minimap-entry"
        className="absolute inset-e-0 bottom-10 h-18.25 w-25.75"
        onPointerDownCapture={handleMiniMapPointerDownCapture}
        onPointerUpCapture={handleMiniMapPointerUpCapture}
      >
        {children}
      </div>

      <DialogContent className="h-225 max-h-[calc(100dvh-2rem)] w-360 max-w-[calc(100vw-2rem)] overflow-hidden">
        <SchematicOverviewContent onRequestClose={handleClose} />
      </DialogContent>
    </Dialog>
  )
}

export default memo(SchematicOverviewEntry)
