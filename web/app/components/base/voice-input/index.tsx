import type { Ref } from 'react'
import type { VoiceRecorder } from './recorder'
import type { SpeechToTextTarget } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { transcribeAudio } from './api'
import { startVoiceRecorder } from './recorder'

const MAX_RECORDING_DURATION = 600

type VoiceInputStatus = 'starting' | 'recording' | 'converting'

type VoiceInputProps = {
  ref?: Ref<HTMLDivElement>
  onConverted: (text: string) => void
  onCancel: () => void
  onBeforeTranscribe?: () => Promise<unknown>
  onError?: (error?: unknown) => void
  onStartError?: (error: unknown) => void
  target: SpeechToTextTarget
}

function VoiceInput({
  ref,
  onCancel,
  onBeforeTranscribe,
  onConverted,
  onError,
  onStartError,
  target,
}: VoiceInputProps) {
  const { t } = useTranslation(['common'])
  const recorderRef = useRef<VoiceRecorder | null>(null)
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const canvasContextRef = useRef<CanvasRenderingContext2D | null>(null)
  const canvasSizeRef = useRef({ height: 0, width: 0 })
  const drawRecordIdRef = useRef<number | null>(null)
  const mountedRef = useRef(true)
  const stopRequestedRef = useRef(false)
  const cancelledRef = useRef(false)
  const setupAbortControllerRef = useRef<AbortController | null>(null)
  const transcriptionAbortControllerRef = useRef<AbortController | null>(null)
  const [duration, setDuration] = useState(0)
  const [status, setStatus] = useState<VoiceInputStatus>('starting')
  const handleRecorderStartError = useEffectEvent((error: unknown) => {
    onStartError?.(error)
    onCancel()
  })

  const stopDrawing = useCallback(() => {
    if (drawRecordIdRef.current !== null) cancelAnimationFrame(drawRecordIdRef.current)
    drawRecordIdRef.current = null
    const { height, width } = canvasSizeRef.current
    canvasContextRef.current?.clearRect(0, 0, width, height)
  }, [])

  const drawRecord = useCallback(function drawFrame() {
    const recorder = recorderRef.current
    const context = canvasContextRef.current
    const { height, width } = canvasSizeRef.current
    if (!recorder || !context || !height || !width) return

    const frequencyData = new Uint8Array(recorder.analyser.frequencyBinCount)
    recorder.analyser.getByteFrequencyData(frequencyData)
    const lineCount = Math.max(1, Math.floor(width / 3))
    const sampleStep = Math.max(1, Math.floor(frequencyData.length / lineCount))

    context.clearRect(0, 0, width, height)
    context.beginPath()
    for (let index = 0; index < lineCount; index++) {
      const amplitude = frequencyData[index * sampleStep] ?? 0
      const lineHeight = Math.max(1, (amplitude / 255) * height)
      const x = index * 3
      if (context.roundRect) context.roundRect(x, height - lineHeight, 2, lineHeight, [1, 1, 0, 0])
      else context.rect(x, height - lineHeight, 2, lineHeight)
    }
    context.fill()
    context.closePath()
    drawRecordIdRef.current = requestAnimationFrame(drawFrame)
  }, [])

  const handleStopRecorder = useCallback(async () => {
    const recorder = recorderRef.current
    if (!recorder || status !== 'recording' || stopRequestedRef.current) return

    stopRequestedRef.current = true
    setStatus('converting')
    stopDrawing()
    let mp3Blob: Blob
    try {
      mp3Blob = await recorder.stop()
    } catch {
      if (mountedRef.current && !cancelledRef.current) {
        onError?.()
        onCancel()
      }
      return
    }
    if (cancelledRef.current) return

    try {
      await onBeforeTranscribe?.()
    } catch {
      if (mountedRef.current && !cancelledRef.current) onCancel()
      return
    }
    if (cancelledRef.current) return

    const file = new File([mp3Blob], 'temp.mp3', { type: 'audio/mp3' })
    const abortController = new AbortController()
    transcriptionAbortControllerRef.current = abortController
    await runWithCleanup(
      async () => {
        try {
          const audioResponse = await transcribeAudio(target, file, abortController.signal)
          if (mountedRef.current && !cancelledRef.current) onConverted(audioResponse.text)
        } catch (error) {
          if (mountedRef.current && !cancelledRef.current) onError?.(error)
        }
      },
      () => {
        transcriptionAbortControllerRef.current = null
        if (mountedRef.current && !cancelledRef.current) onCancel()
      },
    )
  }, [onBeforeTranscribe, onCancel, onConverted, onError, status, stopDrawing, target])

  const handleCancel = useCallback(() => {
    cancelledRef.current = true
    setupAbortControllerRef.current?.abort()
    transcriptionAbortControllerRef.current?.abort()
    void recorderRef.current?.cancel()
    onCancel()
  }, [onCancel])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const devicePixelRatio = window.devicePixelRatio || 1
    const { height, width } = canvas.getBoundingClientRect()
    canvas.width = devicePixelRatio * width
    canvas.height = devicePixelRatio * height
    canvasSizeRef.current = { height, width }
    const context = canvas.getContext('2d')
    if (!context) return
    context.scale(devicePixelRatio, devicePixelRatio)
    context.fillStyle = 'rgba(209, 224, 255, 1)'
    canvasContextRef.current = context
  }, [])

  useEffect(() => {
    mountedRef.current = true
    cancelledRef.current = false
    let effectCancelled = false
    const abortController = new AbortController()
    setupAbortControllerRef.current = abortController
    void startVoiceRecorder(abortController.signal)
      .then((recorder) => {
        if (setupAbortControllerRef.current === abortController)
          setupAbortControllerRef.current = null
        if (effectCancelled) {
          void recorder.cancel()
          return
        }
        recorderRef.current = recorder
        setStatus('recording')
        drawRecord()
      })
      .catch((error: unknown) => {
        if (setupAbortControllerRef.current === abortController)
          setupAbortControllerRef.current = null
        if (effectCancelled || abortController.signal.aborted) return
        handleRecorderStartError(error)
      })

    return () => {
      effectCancelled = true
      mountedRef.current = false
      cancelledRef.current = true
      abortController.abort()
      transcriptionAbortControllerRef.current?.abort()
      stopDrawing()
      void recorderRef.current?.cancel()
    }
  }, [drawRecord, stopDrawing])

  useEffect(() => {
    if (status !== 'recording') return
    const intervalId = window.setInterval(() => {
      setDuration((currentDuration) => currentDuration + 1)
    }, 1000)
    return () => window.clearInterval(intervalId)
  }, [status])

  useEffect(() => {
    if (duration >= MAX_RECORDING_DURATION && status === 'recording') void handleStopRecorder()
  }, [duration, handleStopRecorder, status])

  const minutes = Math.floor(duration / 60)
    .toString()
    .padStart(2, '0')
  const seconds = (duration % 60).toString().padStart(2, '0')
  const isStarting = status === 'starting'
  const isRecording = status === 'recording'
  const isConverting = status === 'converting'

  return (
    <div
      ref={ref}
      className="absolute inset-0 rounded-xl bg-linear-[131deg,#2250f2_0%,#0ebcf3_100%] shadow-lg"
    >
      <div className="absolute inset-[1.5px] flex items-center overflow-hidden rounded-[10.5px] bg-util-colors-blue-brand-blue-brand-50 py-3.5 ps-[14.5px] pe-[6.5px] dark:bg-components-panel-bg">
        <canvas ref={canvasRef} className="absolute inset-s-0 bottom-0 h-4 w-full" />
        {(isStarting || isConverting) && (
          <div
            className="me-2 i-ri-loader-2-line size-4 animate-spin text-text-accent"
            aria-hidden="true"
          />
        )}
        <div className="grow">
          {isStarting && (
            <div className="text-sm text-text-tertiary" role="status">
              {t(($) => $['voiceInput.starting'], { ns: 'common' })}
            </div>
          )}
          {isRecording && (
            <div className="text-sm text-text-tertiary">
              {t(($) => $['voiceInput.speaking'], { ns: 'common' })}
            </div>
          )}
          {isConverting && (
            <div
              className="bg-linear-[91.92deg,#104ae1_-1.74%,#0098ee_75.74%] bg-clip-text text-sm text-transparent dark:bg-linear-[91.92deg,#6694ff_-1.74%,#36bffa_75.74%]"
              role="status"
            >
              {t(($) => $['voiceInput.converting'], { ns: 'common' })}
            </div>
          )}
        </div>
        {isRecording && (
          <button
            type="button"
            className="me-1 flex size-8 items-center justify-center rounded-lg outline-hidden hover:bg-state-accent-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            aria-label={t(($) => $['voiceInput.stop'], { ns: 'common' })}
            onClick={handleStopRecorder}
          >
            <span className="i-ri-stop-circle-line size-5 text-text-accent" aria-hidden="true" />
          </button>
        )}
        {(isStarting || isConverting) && (
          <button
            type="button"
            className="me-1 flex size-8 items-center justify-center rounded-lg outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
            aria-label={t(($) => $['operation.cancel'], { ns: 'common' })}
            onClick={handleCancel}
          >
            <span className="i-ri-close-line size-4 text-text-tertiary" aria-hidden="true" />
          </button>
        )}
        <div
          role="timer"
          className={cn(
            'w-11.25 ps-1 text-xs font-medium',
            duration > 500 ? 'text-text-destructive' : 'text-text-secondary',
          )}
        >
          {`${minutes}:${seconds}`}
        </div>
      </div>
    </div>
  )
}

export default VoiceInput
