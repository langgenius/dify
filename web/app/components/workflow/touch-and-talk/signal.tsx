import type { RefObject } from 'react'
import type { XYPosition } from 'reactflow'
import type { VoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { useEffect, useRef } from 'react'
import styles from './signal.module.css'

type SignalProps = {
  point: XYPosition
  recorderRef: RefObject<VoiceRecorder | null>
  phase: 'ready' | 'starting' | 'speaking' | 'converting' | 'planning'
}

export default function Signal({ point, phase, recorderRef }: SignalProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const loading = phase === 'converting' || phase === 'planning'
  useEffect(() => {
    const canvas = canvasRef.current
    const ctx = canvas?.getContext('2d')
    const analyser = recorderRef.current?.analyser
    if (!ctx || !canvas || !analyser || phase !== 'speaking') return

    const bins = new Uint8Array(analyser.frequencyBinCount)
    const bars = 33
    const levels = new Float32Array(bars)
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const binWidth = analyser.context.sampleRate / analyser.fftSize
    let frame = 0
    let last = -Infinity
    ctx.fillStyle = getComputedStyle(canvas).color
    const draw = (time: number) => {
      frame = requestAnimationFrame(draw)
      if (time - last < (reduced ? 125 : 30)) return
      last = time
      analyser.getByteFrequencyData(bins)
      ctx.clearRect(0, 0, canvas.width, canvas.height)
      ctx.beginPath()
      // Log-spaced voice frequencies, mirrored around the low frequencies in the middle.
      for (let i = 0; i < bars; i++) {
        const band = Math.abs(i - 16)
        const start = Math.floor((90 * 1.26 ** band) / binWidth)
        const end = Math.max(start + 1, Math.ceil((90 * 1.26 ** (band + 1)) / binWidth))
        let peak = 0
        for (let j = start; j < end; j++) peak = Math.max(peak, bins[j] ?? 0)
        const level = Math.max(peak / 255, (levels[i] ?? 0) * 0.82)
        levels[i] = level
        const height = 6 + level ** 1.6 * 54
        ctx.roundRect(i * 10, (64 - height) / 2, 6, height, 3)
      }
      ctx.fill()
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [phase, recorderRef])

  return (
    <div
      aria-hidden="true"
      className={styles.signal}
      data-loading={loading}
      style={{
        left: loading
          ? `clamp(24px, ${point.x}px, 100% - 24px)`
          : `clamp(116px, ${point.x}px, 100% - 116px)`,
        top: `clamp(28px, ${point.y}px, 100% - 28px)`,
      }}
    >
      {loading && <div className={styles.ripple} />}
      <div className={styles.capsule}>
        <div className={styles.spectrum}>
          <span className="i-ri-mic-fill size-5" />
          <canvas ref={canvasRef} width={326} height={64} className="h-8 w-40" />
        </div>
        {loading && (
          <span className={styles.spinner}>
            <span className="i-ri-sparkling-2-fill size-5" />
          </span>
        )}
      </div>
    </div>
  )
}
