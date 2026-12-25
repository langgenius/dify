import type { RefObject } from 'react'
import type { XYPosition } from 'reactflow'
import type { Phase } from './use-session'
import type { VoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { startVoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'

type RecordingOptions = {
  appId: string
  origin?: XYPosition
  sessionRef: RefObject<AbortController | null>
  setPhase: (phase: Phase) => void
  setError: (error: string) => void
  setText: (text: string) => void
  plan: (text: string, point?: XYPosition) => Promise<void>
}

export function useRecording({
  appId,
  origin,
  sessionRef,
  setPhase,
  setError,
  setText,
  plan,
}: RecordingOptions) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const describeError = useRequestErrorDescriber()
  const recorderRef = useRef<VoiceRecorder | null>(null)
  const pointerRef = useRef<number | null>(null)
  const [composerRecording, setComposerRecording] = useState(false)
  const hold = useTimeout()
  const limit = useTimeout()
  const params = { app_id: appId }

  useEffect(
    () => () => {
      void recorderRef.current?.cancel()
    },
    [],
  )
  const cancelRecording = () => {
    pointerRef.current = null
    hold.clear()
    limit.clear()
    setComposerRecording(false)
    const active = recorderRef.current
    recorderRef.current = null
    void active?.cancel()
    sessionRef.current?.abort()
    setPhase('review')
  }
  const finish = async (point = origin) => {
    if (pointerRef.current === null) return
    pointerRef.current = null
    hold.clear()
    limit.clear()
    setComposerRecording(false)
    const active = recorderRef.current
    const request = sessionRef.current
    if (!active || !request) {
      request?.abort()
      setPhase('review')
      return
    }
    setPhase('converting')
    try {
      const audio = await active.stop()
      recorderRef.current = null
      if (request.signal.aborted) return
      const { text } = await consoleClient.apps.byAppId.workflowDictation.post(
        {
          params,
          body: { file: new File([audio], 'instruction.mp3', { type: 'audio/mp3' }) },
        },
        { signal: request.signal },
      )
      if (request.signal.aborted) return
      if (text.trim()) {
        setText(text)
        await plan(text, point)
      } else setPhase('review')
    } catch (cause) {
      if (request.signal.aborted) return
      const failedRecorder = recorderRef.current
      recorderRef.current = null
      void failedRecorder?.cancel()
      setError(
        failedRecorder
          ? t(($) => $['operation.audioSourceUnavailable'], { ns: 'common' })
          : `${t(($) => $['modelProvider.speechToTextModel.key'], { ns: 'modelProvider' })}: ${describeError(cause)}`,
      )
      setPhase('review')
    }
  }

  const record = async (point: XYPosition, fromComposer = false) => {
    setComposerRecording(fromComposer)
    setError('')
    const request = new AbortController()
    sessionRef.current = request
    setPhase('starting')
    try {
      const active = await startVoiceRecorder(request.signal)
      if (request.signal.aborted) {
        await active.cancel()
        return
      }
      recorderRef.current = active
      setPhase('speaking')
      limit.start(60000, () => {
        void finish(point)
      })
    } catch {
      if (request.signal.aborted) return
      pointerRef.current = null
      setComposerRecording(false)
      setError(t(($) => $['voiceInput.notAllow'], { ns: 'common' }))
      setPhase('review')
    }
  }

  return {
    record,
    finish,
    cancelRecording,
    composerRecording,
    recorderRef,
    pointerRef,
    hold,
  }
}
