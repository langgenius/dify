import type { FragmentDependency } from '@dify/contracts/api/console/apps/types.gen'
import type { CSSProperties } from 'react'
import type { Props } from './use-session'
import { Button } from '@langgenius/dify-ui/button'
import { useHotkey } from '@tanstack/react-hotkeys'
import { Suspense, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { isImeComposing } from '@/utils/ime'
import Activity from './activity'
import Composer from './composer'
import Install from './install'
import Picker from './picker'
import Signal from './signal'
import styles from './signal.module.css'
import { useSession } from './use-session'

export default function PointAndTalk(props: Props) {
  const [dependencies, setDependencies] = useState<FragmentDependency[]>()
  return dependencies ? (
    <Suspense fallback={null}>
      <Install dependencies={dependencies} close={props.close} />
    </Suspense>
  ) : (
    <VoiceTask {...props} offerInstall={setDependencies} />
  )
}

function VoiceTask(props: Props & { offerInstall: (dependencies: FragmentDependency[]) => void }) {
  const { voiceEnabled } = props
  const session = useSession(props)
  const { phase, marker, activity, composerRecording, recorderRef, cancelTask } = session
  const { t } = useTranslation(['workflow', 'common'])
  // Preload Composer's extra namespaces while the user points on the canvas so the first click
  // does not suspend for translations.
  useTranslation(['workflowComments', 'difyBuilder'], { useSuspense: false })
  const surfaceRef = useRef<HTMLDivElement>(null)
  // Safari can dispatch the dismissal key just after compositionend.
  const compositionEndRef = useRef(-Infinity)
  const imePending = () => performance.now() - compositionEndRef.current < 50
  useHotkey(
    'Escape',
    (event) => {
      if (event.defaultPrevented || isImeComposing(event) || imePending()) return
      event.preventDefault()
      event.stopPropagation()
      if (!event.repeat) cancelTask()
    },
    { target: surfaceRef, ignoreInputs: false, preventDefault: false, stopPropagation: false },
  )
  const composing =
    phase === 'review' || (composerRecording && (phase === 'starting' || phase === 'speaking'))
  const processing = phase === 'planning' || phase === 'converting'
  const cancelRef = useRef<HTMLButtonElement>(null)
  useLayoutEffect(() => {
    if (!composing && phase !== 'ready') cancelRef.current?.focus({ preventScroll: true })
  }, [phase, composing])
  const instruction = voiceEnabled
    ? t(($) => $['pointAndTalk.hint'], { ns: 'workflow' })
    : t(($) => $['pointAndTalk.textHint'], { ns: 'workflow' })

  const status =
    phase === 'ready'
      ? instruction
      : phase === 'review'
        ? ''
        : phase === 'planning'
          ? t(($) => $.loading, { ns: 'common' })
          : t(($) => $[`voiceInput.${phase}`], { ns: 'common' })
  return (
    <div
      ref={surfaceRef}
      onCompositionStart={() => {
        compositionEndRef.current = Infinity
      }}
      onCompositionEnd={() => {
        compositionEndRef.current = performance.now()
      }}
      className={`absolute inset-0 isolate ${styles.surface}`}
      style={
        marker && ({ '--point-x': `${marker.x}px`, '--point-y': `${marker.y}px` } as CSSProperties)
      }
    >
      <span className="sr-only" role="status">
        {status}
      </span>
      <Picker session={session} voiceEnabled={voiceEnabled} instruction={instruction} />
      {marker && !composing && (voiceEnabled || phase !== 'ready') && (
        <Signal
          phase={phase}
          recorderRef={recorderRef}
          onCancel={cancelTask}
          cancelRef={cancelRef}
        />
      )}
      {phase === 'planning' && activity && <Activity activity={activity} />}
      {!composing && !processing && (
        <div
          className={`absolute ${marker && marker.y < 144 ? 'bottom-16' : 'top-16'} left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-full border border-divider-subtle bg-components-panel-bg py-1.5 ps-4 pe-2 text-text-primary shadow-lg`}
        >
          <div className="flex items-center gap-2 system-sm-medium" aria-hidden="true">
            <span
              className={`${phase !== 'ready' ? 'i-ri-mic-line' : 'i-ri-sparkling-2-fill'} size-5 text-text-accent`}
              aria-hidden="true"
            />
            {status}
          </div>
          <Button ref={cancelRef} type="button" size="sm" onClick={cancelTask}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
        </div>
      )}

      {composing && (
        <Suspense fallback={null}>
          <Composer session={session} voiceEnabled={voiceEnabled} imePending={imePending} />
        </Suspense>
      )}
    </div>
  )
}
