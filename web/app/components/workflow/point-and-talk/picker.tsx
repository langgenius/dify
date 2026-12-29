import type { Session } from './use-session'
import { useLayoutEffect, useRef } from 'react'
import { useReactFlow } from 'reactflow'
import styles from './signal.module.css'

export default function Picker({
  session,
  voiceEnabled,
  instruction,
}: {
  session: Session
  voiceEnabled: boolean
  instruction: string
}) {
  const {
    phase,
    marker,
    pointerRef,
    setMarker,
    setOrigin,
    hold,
    record,
    finish,
    setPhase,
    cancelTask: close,
  } = session
  const { screenToFlowPosition } = useReactFlow()
  const pickerCursor = voiceEnabled ? styles.picker : 'cursor-text'
  const pickerRef = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    pickerRef.current?.focus({ preventScroll: true })
  }, [])
  return (
    <button
      type="button"
      ref={pickerRef}
      disabled={phase !== 'ready'}
      aria-label={instruction}
      className={`absolute inset-0 touch-none select-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-text-accent ${phase === 'ready' && !marker ? pickerCursor : phase === 'speaking' || phase === 'starting' ? 'cursor-none' : 'cursor-default'}`}
      onContextMenu={(event) => event.preventDefault()}
      onPointerDown={(event) => {
        if (
          phase !== 'ready' ||
          event.button !== 0 ||
          !event.isPrimary ||
          pointerRef.current !== null
        )
          return
        pointerRef.current = event.pointerId
        const box = event.currentTarget.getBoundingClientRect()
        setMarker({ x: event.clientX - box.left, y: event.clientY - box.top })
        event.currentTarget.setPointerCapture(event.pointerId)
        const point = screenToFlowPosition({ x: event.clientX, y: event.clientY })
        setOrigin(point)
        if (voiceEnabled) hold.start(180, () => void record(point))
      }}
      onPointerUp={(event) => {
        if (pointerRef.current === event.pointerId) void finish()
      }}
      onLostPointerCapture={(event) => {
        if (pointerRef.current === event.pointerId) close()
      }}
      onPointerCancel={close}
      onClick={(event) => {
        if (event.detail || phase !== 'ready') return
        const box = event.currentTarget.getBoundingClientRect()
        setMarker({ x: box.width / 2, y: box.height / 2 })
        setOrigin(
          screenToFlowPosition({ x: box.left + box.width / 2, y: box.top + box.height / 2 }),
        )
        setPhase('review')
      }}
    />
  )
}
