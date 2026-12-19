import type {
  ClarificationTurn,
  FragmentDependency,
  FragmentOperation,
  FragmentResult,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CSSProperties } from 'react'
import type { XYPosition } from 'reactflow'
import type { Edge, Node, ToolWithProvider } from '../types'
import type { VoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useAtomValue } from 'jotai'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useReactFlow } from 'reactflow'
import { v4 as uuid } from 'uuid'
import { startVoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { isChatflowAtom } from '../editor-resource/state'
import { useCollaborativeWorkflow } from '../hooks/use-collaborative-workflow'
import useInspectVarsCrud from '../hooks/use-inspect-vars-crud'
import { useNodesMetaData } from '../hooks/use-nodes-meta-data'
import { useNodesSyncDraft } from '../hooks/use-nodes-sync-draft'
import { useNodesReadOnly, useWorkflow } from '../hooks/use-workflow'
import { useWorkflowHistory, WorkflowHistoryEvent } from '../hooks/use-workflow-history'
import { ApplyError, snapshotCanvas, stageFragment } from './fragment'
import Install from './install'
import Playback from './playback'
import Signal from './signal'
import styles from './signal.module.css'

type Props = { appId: string; tools?: ToolWithProvider[]; close: () => void }
type Phase = 'ready' | 'starting' | 'speaking' | 'converting' | 'planning' | 'review'

export default function TouchAndTalk(props: Props) {
  const [dependencies, setDependencies] = useState<FragmentDependency[]>()
  return (
    <>
      {!dependencies && <VoiceTask {...props} offerInstall={setDependencies} />}
      <Dialog
        open={!!dependencies?.length}
        onOpenChange={(open) => {
          if (!open) setDependencies([])
        }}
        onOpenChangeComplete={(open) => {
          if (!open) props.close()
        }}
      >
        {dependencies && <Install dependencies={dependencies} close={() => setDependencies([])} />}
      </Dialog>
    </>
  )
}

function VoiceTask({
  appId,
  tools,
  close,
  offerInstall,
}: Props & { offerInstall: (dependencies: FragmentDependency[]) => void }) {
  const { t } = useTranslation([
    'workflow',
    'common',
    'workflowGenerator',
    'modelProvider',
    'workflowComments',
  ])
  const describeError = useRequestErrorDescriber()
  const { screenToFlowPosition } = useReactFlow()
  const graph = useCollaborativeWorkflow()
  const { deleteNodeInspectorVars } = useInspectVarsCrud()
  const isChatflow = useAtomValue(isChatflowAtom)
  const { nodesMap, nodes: catalog } = useNodesMetaData()
  const available = catalog
    .map((node) => node.metaData.type)
    .filter((type) => !['start-placeholder', 'loop-start', 'iteration-start'].includes(type))
  const { validateGraphConnection } = useWorkflow()
  const { getNodesReadOnly } = useNodesReadOnly()
  const { saveStateToHistory } = useWorkflowHistory()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const [phase, setPhase] = useState<Phase>('ready')
  const [origin, setOrigin] = useState<XYPosition>()
  const [text, setText] = useState('')
  const [turns, setTurns] = useState<{ id: string; turn: ClarificationTurn }[]>([])
  const followingUp = turns.length > 0
  const recording = phase === 'starting' || phase === 'speaking' || phase === 'converting'
  const dictating = followingUp && (phase === 'starting' || phase === 'speaking')
  const composing = phase === 'review' || dictating
  const replyLabel = t(($) => $['comments.placeholder.reply'], { ns: 'workflowComments' })
  const [error, setError] = useState('')
  const [applyError, setApplyError] = useState('')
  const [operations, setOperations] = useState<FragmentOperation[]>([])
  const [marker, setMarker] = useState<XYPosition>()
  const sessionRef = useRef<AbortController | null>(null)
  const recorderRef = useRef<VoiceRecorder | null>(null)
  const pointerRef = useRef<number | null>(null)
  const hold = useTimeout()
  const limit = useTimeout()
  const params = { app_id: appId }
  const instruction = t(($) => $['touchAndTalk.hint'], { ns: 'workflow' })
  const failed = t(($) => $['workflowGenerator.applyFailed'], { ns: 'workflowGenerator' })

  const cancelTask = () => {
    sessionRef.current?.abort()
    setOperations([])
    close()
  }
  useEffect(() => {
    const cancel = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        sessionRef.current?.abort()
        close()
      }
    }
    window.addEventListener('keydown', cancel)
    return () => window.removeEventListener('keydown', cancel)
  }, [close])

  useEffect(
    () => () => {
      sessionRef.current?.abort()
      void recorderRef.current?.cancel()
    },
    [],
  )

  const plan = async (instruction: string, point = origin, diagnostic = '') => {
    if (!point) return
    sessionRef.current?.abort()
    const request = new AbortController()
    sessionRef.current = request
    setError('')
    setApplyError('')
    setPhase('planning')
    try {
      const original = graph.getState()
      const events = await consoleClient.apps.byAppId.workflowFragment.post(
        {
          params,
          body: {
            instruction: instruction.trim(),
            ...(diagnostic && { apply_error: diagnostic }),
            ...(followingUp && {
              previous_turns: (turns.length <= 6 ? turns : [turns[0]!, ...turns.slice(-5)]).map(
                ({ turn }) => turn,
              ),
            }),
            available_types: available,
            ...snapshotCanvas(original, point),
          },
        },
        { signal: request.signal, context: { stream: true } },
      )
      for await (const frame of events) {
        if (request.signal.aborted) return
        if (frame.event === 'plan') setOperations(frame.plan.operations)
        else if (frame.event === 'error') {
          setError(
            `${t(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' })}: ${frame.message}`,
          )
          return
        } else if (frame.event === 'result') {
          const dependencies = frame.plan.dependencies ?? []
          const clarification = frame.plan.clarification?.trim()
          if (clarification) {
            const entry = { id: uuid(), turn: { instruction: instruction.trim(), clarification } }
            setTurns((previous) => [...previous, entry])
            setText('')
          } else if (!frame.plan.operations.length && !dependencies.length)
            setError(
              t(($) => $['workflowGenerator.errors.EMPTY_PLAN'], { ns: 'workflowGenerator' }),
            )
          else if (!frame.plan.operations.length || apply(frame, point, original)) {
            request.abort()
            if (dependencies.length) offerInstall(dependencies)
            else close()
          }
          return
        }
      }
      if (!request.signal.aborted)
        setError(t(($) => $['workflowGenerator.generateFailed'], { ns: 'workflowGenerator' }))
    } catch (cause) {
      if (!request.signal.aborted)
        setError(
          `${t(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' })}: ${describeError(cause)}`,
        )
    } finally {
      if (!request.signal.aborted) {
        setOperations([])
        setPhase('review')
      }
    }
  }

  const finish = async (point = origin) => {
    if (pointerRef.current === null && !followingUp) return
    pointerRef.current = null
    hold.clear()
    limit.clear()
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

  const record = async (point: XYPosition) => {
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
      setError(t(($) => $['voiceInput.notAllow'], { ns: 'common' }))
      setPhase('review')
    }
  }

  function apply(
    result: FragmentResult,
    point: XYPosition,
    original: { nodes: Node[]; edges: Edge[] },
  ) {
    const current = graph.getState()
    let next: ReturnType<typeof stageFragment>
    try {
      if (getNodesReadOnly())
        throw new ApplyError(
          'Canvas is read-only. Ask the author to restore editing before retrying.',
        )
      next = stageFragment(current, result, {
        originalNodes: original.nodes,
        originalEdges: original.edges,
        isChatflow,
        origin: point,
        tools: tools ?? [],
        defaults: nodesMap,
        available,
        validate: validateGraphConnection,
      })
      if (!current.applyGraphEdit(next.nodes, next.edges))
        throw new ApplyError(
          'Collaborative editor rejected the edit. Check the edit lock before retrying.',
        )
    } catch (cause) {
      setApplyError(
        cause instanceof ApplyError
          ? cause.message
          : 'Editor could not construct the graph. Check node settings, bindings and connections.',
      )
      return false
    }
    saveStateToHistory(WorkflowHistoryEvent.NodeChange)
    const survivors = new Set(next.nodes.map((n) => n.id))
    for (const node of current.nodes)
      if (!survivors.has(node.id)) void deleteNodeInspectorVars?.(node.id)
    void handleSyncWorkflowDraft()
    return true
  }

  return (
    <div
      className={`absolute inset-0 ${styles.surface}`}
      style={
        marker && ({ '--touch-x': `${marker.x}px`, '--touch-y': `${marker.y}px` } as CSSProperties)
      }
    >
      <button
        type="button"
        aria-label={instruction}
        className={`absolute inset-0 touch-none select-none ${phase === 'ready' && !marker ? styles.picker : phase === 'speaking' || phase === 'starting' ? 'cursor-none' : 'cursor-default'}`}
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
          hold.start(180, () => {
            void record(point)
          })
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
      {origin && operations.length > 0 && (
        <Playback operations={operations} nodes={graph.getState().nodes} origin={origin} />
      )}
      {marker && phase !== 'review' && !dictating && !operations.length && (
        <Signal phase={phase} recorderRef={recorderRef} />
      )}
      {!composing && (
        <div
          className={`absolute ${marker && marker.y < 144 ? 'bottom-16' : 'top-16'} left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-full border border-divider-subtle bg-components-panel-bg py-1.5 ps-4 pe-2 text-text-primary shadow-lg`}
        >
          <div className="flex items-center gap-2 system-sm-medium" role="status">
            <span className="i-ri-mic-line size-5 text-text-accent" aria-hidden="true" />
            {phase === 'ready'
              ? instruction
              : phase === 'planning'
                ? t(($) => $.loading, { ns: 'common' })
                : t(($) => $[`voiceInput.${phase}`], { ns: 'common' })}
          </div>
          <Button type="button" size="sm" onClick={cancelTask}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </Button>
        </div>
      )}
      {marker && (
        <form
          inert={!composing}
          aria-hidden={!composing}
          onSubmit={(event) => {
            event.preventDefault()
            if (phase === 'review' && text.trim()) void plan(text, origin, applyError)
          }}
          className={`${styles.composer} absolute flex w-96 flex-col gap-3 overflow-auto rounded-2xl border border-divider-subtle bg-components-panel-bg p-3 text-text-primary shadow-lg`}
        >
          <div className="flex items-center gap-2 system-sm-medium" role="status">
            <span className="i-ri-mic-line size-5 text-text-accent" aria-hidden="true" />
            {applyError
              ? failed
              : dictating
                ? t(($) => $[`voiceInput.${phase}`], { ns: 'common' })
                : followingUp
                  ? replyLabel
                  : t(($) => $['workflowGenerator.instruction'], { ns: 'workflowGenerator' })}
            {origin && phase === 'review' && !followingUp && (
              <span className="ms-auto system-xs-regular text-text-tertiary">
                {Math.round(origin.x)}, {Math.round(origin.y)}
              </span>
            )}
          </div>
          {followingUp && (
            <div
              className="flex min-h-20 flex-col-reverse gap-3 overflow-y-auto system-sm-regular"
              aria-live="polite"
            >
              {turns
                .map(({ id, turn: { instruction, clarification } }) => (
                  <div key={id} className="flex flex-col gap-2 wrap-anywhere whitespace-pre-wrap">
                    <p className="max-w-[85%] self-end rounded-xl bg-background-default-subtle px-3 py-2 text-text-secondary">
                      {instruction}
                    </p>
                    <div className="flex gap-2">
                      <span
                        aria-hidden
                        className="mt-0.5 i-ri-sparkling-2-fill size-4 shrink-0 text-text-accent"
                      />
                      <p>{clarification}</p>
                    </div>
                  </div>
                ))
                .reverse()}
            </div>
          )}
          {applyError ? (
            <>
              <p className="max-h-24 overflow-auto system-sm-regular wrap-anywhere whitespace-pre-wrap">
                {text}
              </p>
              <div role="alert" className="system-sm-regular wrap-anywhere text-text-destructive">
                {applyError}
              </div>
            </>
          ) : dictating ? (
            <div className="relative min-h-16">
              <Signal inline phase={phase} recorderRef={recorderRef} />
            </div>
          ) : (
            <textarea
              className="min-h-16 rounded-lg bg-components-input-bg-normal p-2 system-sm-regular"
              aria-label={followingUp ? replyLabel : instruction}
              placeholder={followingUp ? replyLabel : undefined}
              disabled={recording}
              onKeyDown={(event) => {
                if (
                  followingUp &&
                  event.key === 'Enter' &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault()
                  event.currentTarget.form?.requestSubmit()
                }
              }}
              maxLength={3000}
              value={text}
              onChange={(event) => {
                setText(event.target.value)
                setError('')
              }}
            />
          )}
          {error && (
            <div role="alert" className="system-sm-regular text-text-destructive">
              {error}
            </div>
          )}
          <div className="flex justify-end gap-2">
            {followingUp && !applyError && (
              <Button
                type="button"
                size="sm"
                className="me-auto"
                disabled={phase === 'starting' || phase === 'converting' || !!text.trim()}
                onClick={() => {
                  if (phase === 'speaking') void finish()
                  else if (phase === 'review' && origin) void record(origin)
                }}
              >
                <span
                  aria-hidden
                  className={
                    phase === 'speaking'
                      ? 'i-ri-stop-circle-fill size-4 text-text-destructive'
                      : 'i-ri-mic-line size-4'
                  }
                />
                {phase === 'speaking'
                  ? t(($) => $['voiceInput.stop'], { ns: 'common' })
                  : t(($) => $['voiceInput.start'], { ns: 'common' })}
              </Button>
            )}
            <Button type="button" size="sm" onClick={cancelTask}>
              {applyError
                ? t(($) => $['touchAndTalk.stop'], { ns: 'workflow' })
                : t(($) => $['operation.cancel'], { ns: 'common' })}
            </Button>
            {!dictating && (
              <Button size="sm" variant="primary" disabled={!text.trim()} type="submit">
                {applyError
                  ? t(($) => $['touchAndTalk.repair'], { ns: 'workflow' })
                  : followingUp
                    ? t(($) => $['operation.send'], { ns: 'common' })
                    : t(($) => $['workflowGenerator.generate'], { ns: 'workflowGenerator' })}
              </Button>
            )}
          </div>
        </form>
      )}
    </div>
  )
}
