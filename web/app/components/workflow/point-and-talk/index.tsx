import type {
  ClarificationTurn,
  FragmentDependency,
  ResolvedFragmentPlan,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CSSProperties } from 'react'
import type { XYPosition } from 'reactflow'
import type { Edge, Node, ToolWithProvider } from '../types'
import type { VoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { isEqual } from 'es-toolkit/predicate'
import { useAtomValue } from 'jotai'
import { atomWithStorage } from 'jotai/utils'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useReactFlow, useStoreApi } from 'reactflow'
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
import { useWorkflowStore } from '../store/workflow'
import Activity from './activity'
import { createActivity } from './activity-buffer'
import EffortSelect from './effort-select'
import {
  ApplyError,
  editFocus,
  EditSuggestion,
  privateDraft,
  renderChanges,
  snapshotCanvas,
  stageFragment,
} from './fragment'
import Install from './install'
import Signal from './signal'
import styles from './signal.module.css'

type Props = { appId: string; voiceEnabled: boolean; tools?: ToolWithProvider[]; close: () => void }
type Phase = 'ready' | 'starting' | 'speaking' | 'converting' | 'planning' | 'review'
const effortAtom = atomWithStorage('dify-point-and-talk-reasoning-effort', 'low')

export default function PointAndTalk(props: Props) {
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
  voiceEnabled,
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
  const { screenToFlowPosition, getViewport, setViewport } = useReactFlow()
  const flowStore = useStoreApi()
  const workflowStore = useWorkflowStore()
  const direction = useDirection()
  const graph = useCollaborativeWorkflow()
  const { deleteNodeInspectorVars } = useInspectVarsCrud()
  const isChatflow = useAtomValue(isChatflowAtom)
  const effort = useAtomValue(effortAtom)
  const { nodesMap, nodes: catalog } = useNodesMetaData()
  const available = catalog
    .map((node) => node.metaData.type)
    .filter((type) => !['start-placeholder', 'loop-start', 'iteration-start'].includes(type))
  const { validateGraphConnection } = useWorkflow()
  const { getNodesReadOnly } = useNodesReadOnly()
  const { saveStateToHistory } = useWorkflowHistory()
  const { handleSyncWorkflowDraft } = useNodesSyncDraft()
  const [phase, setPhase] = useState<Phase>('ready')
  const [activity, setActivity] = useState<ReturnType<typeof createActivity>>()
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
  const [suggestion, setSuggestion] = useState<{
    repair: EditSuggestion
    nodes: Node[]
    edges: Edge[]
  }>()
  const repairContextRef = useRef('')
  const processing = phase === 'planning' || phase === 'converting'
  const [marker, setMarker] = useState<XYPosition>()
  const sessionRef = useRef<AbortController | null>(null)
  const recorderRef = useRef<VoiceRecorder | null>(null)
  const pointerRef = useRef<number | null>(null)
  const hold = useTimeout()
  const limit = useTimeout()
  const params = { app_id: appId }
  const instruction = voiceEnabled
    ? t(($) => $['pointAndTalk.hint'], { ns: 'workflow' })
    : t(($) => $['pointAndTalk.textHint'], { ns: 'workflow' })
  const pickerCursor = voiceEnabled ? styles.picker : 'cursor-text'
  const failed = t(($) => $['workflowGenerator.applyFailed'], { ns: 'workflowGenerator' })

  const cancelTask = () => {
    sessionRef.current?.abort()
    close()
  }
  useEffect(() => {
    const cancel = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !event.defaultPrevented) {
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
    const repair = diagnostic || repairContextRef.current
    if (!point) return
    sessionRef.current?.abort()
    const request = new AbortController()
    sessionRef.current = request
    setError('')
    setApplyError('')
    setSuggestion(undefined)
    const progress = createActivity()
    setActivity(progress)
    setPhase('planning')
    const initial = getViewport()
    let focused: XYPosition | undefined
    const restore = () => {
      if (focused) setViewport(initial)
    }
    request.signal.addEventListener('abort', restore, { once: true })
    const follow = (focus?: XYPosition) => {
      if (!focus || (focused?.x === focus.x && focused.y === focus.y)) return
      const { width, height } = flowStore.getState()
      const panel = workflowStore.getState().rightPanelWidth ?? 0
      if (width <= panel || !height) return
      focused = focus
      const centerX = (width - panel) / 2 + (direction === 'rtl' ? panel : 0)
      setViewport(
        {
          x: centerX - focus.x * initial.zoom,
          y: height / 2 - focus.y * initial.zoom,
          zoom: initial.zoom,
        },
        { duration: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 260 },
      )
    }
    try {
      const original = graph.getState()
      const aliases = new Map<string, string>()
      const removedByContainer = new Set<string>()
      const autoPlaced = new Set<string>()
      let applied = 0
      let baseline: { nodes: Node[]; edges: Edge[] } = original
      const events = await consoleClient.apps.byAppId.workflowFragment.post(
        {
          params,
          body: {
            instruction: instruction.trim(),
            reasoning_effort: effort,
            ...(repair && { apply_error: repair }),
            ...(followingUp && {
              previous_turns: (turns.length <= 6 ? turns : [turns[0]!, ...turns.slice(-5)]).map(
                ({ turn }) => turn,
              ),
            }),
            available_types: available,
            draft: privateDraft(original, nodesMap),
            ...snapshotCanvas(original, point),
          },
        },
        { signal: request.signal, context: { stream: true } },
      )
      for await (const frame of events) {
        if (request.signal.aborted) return
        if (
          frame.event === 'outline' ||
          frame.event === 'generation_progress' ||
          frame.event === 'tool_started' ||
          frame.event === 'tool_finished'
        )
          progress.push(frame)
        if (frame.event === 'error') {
          if (frame.repairable) setApplyError(frame.message)
          else
            setError(
              `${t(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' })}: ${frame.message}`,
            )
          return
        }
        if ((frame.event === 'plan' || frame.event === 'result') && frame.plan.changes) {
          const delta = frame.plan.changes
          if (
            delta.nodes.length ||
            delta.removed.length ||
            delta.links.length ||
            delta.unlinked.length ||
            delta.placements.length
          ) {
            try {
              if (getNodesReadOnly()) throw new ApplyError('Canvas is read-only.')
              const current = graph.getState()
              const next = renderChanges(current, baseline, delta, point, nodesMap)
              commit(next)
              applied += 1
              // Keep the request baseline for unrelated concurrent changes. Adopting them
              // here could let a later server frame overwrite an author's newer settings.
              const changed = new Set([
                ...delta.nodes.map((n) => n.id),
                ...delta.removed,
                ...delta.placements.map((p) => p.id),
              ])
              for (const link of [...delta.links, ...delta.unlinked]) {
                changed.add(link.source)
                changed.add(link.target)
              }
              for (const n of [...baseline.nodes, ...next.nodes])
                if (changed.has(n.id) && n.parentId) changed.add(n.parentId)
              const incident = (e: Edge) => changed.has(e.source) || changed.has(e.target)
              baseline = {
                nodes: [
                  ...baseline.nodes.filter((n) => !changed.has(n.id)),
                  ...next.nodes.filter((n) => changed.has(n.id)),
                ],
                edges: [
                  ...baseline.edges.filter((e) => !incident(e)),
                  ...next.edges.filter(incident),
                ],
              }
              const focus = delta.placements.at(-1)?.id ?? delta.nodes.at(-1)?.id
              if (focus) follow(editFocus(next.nodes, [{ kind: 'move', id: focus }], aliases))
            } catch (cause) {
              setApplyError(
                cause instanceof ApplyError
                  ? cause.message
                  : 'Editor could not render the draft changes.',
              )
              return
            }
          }
        } else if (frame.event === 'plan' || frame.event === 'result') {
          // Frames are cumulative. Retry only the pending suffix: a binding can arrive
          // before its link, or a container before the child it collects.
          const pending = frame.plan.operations
            .slice(applied)
            .filter(
              (op) => op.kind !== 'delete' || !removedByContainer.has(aliases.get(op.id) ?? op.id),
            )
          if (pending.length && !frame.plan.clarification) {
            try {
              const next = apply(
                { ...frame, plan: { ...frame.plan, operations: pending } },
                point,
                baseline,
                aliases,
                autoPlaced,
                frame.event === 'result',
              )
              if (next) {
                applied = frame.plan.operations.length
                const survivors = new Set(next.nodes.map((n) => n.id))
                for (const node of baseline.nodes) {
                  if (node.parentId && !survivors.has(node.parentId) && !survivors.has(node.id))
                    removedByContainer.add(node.id)
                }
                baseline = next
                follow(editFocus(next.nodes, pending, aliases))
              }
            } catch (cause) {
              if (
                cause instanceof EditSuggestion &&
                (cause.operations.some((op) => op.kind === 'delete') ||
                  pending.every(
                    (op) =>
                      op.kind === 'link' &&
                      cause.operations.some((link) => link.target === op.target),
                  ))
              ) {
                setSuggestion({ repair: cause, nodes: baseline.nodes, edges: baseline.edges })
              }
              setApplyError(
                cause instanceof ApplyError
                  ? cause.message
                  : 'Editor could not construct the graph. Check node settings, bindings and connections.',
              )
              return
            }
          }
        }
        if (frame.event === 'result') {
          const dependencies = frame.plan.dependencies ?? []
          const clarification = frame.plan.clarification?.trim()
          if (clarification) {
            repairContextRef.current = repair
            const entry = { id: uuid(), turn: { instruction: instruction.trim(), clarification } }
            setTurns((previous) => [...previous, entry])
            setText('')
          } else if (!applied && !frame.plan.operations.length && !dependencies.length)
            setError(
              t(($) => $['workflowGenerator.errors.EMPTY_PLAN'], { ns: 'workflowGenerator' }),
            )
          else {
            request.signal.removeEventListener('abort', restore)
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
        request.signal.removeEventListener('abort', restore)
        restore()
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
    result: { model: string; provider: string; plan: ResolvedFragmentPlan },
    point: XYPosition,
    original: { nodes: Node[]; edges: Edge[] },
    aliases: Map<string, string>,
    autoPlaced: Set<string>,
    final: boolean,
  ) {
    const current = graph.getState()
    let next: ReturnType<typeof stageFragment>
    if (getNodesReadOnly())
      throw new ApplyError(
        'Canvas is read-only. Ask the author to restore editing before retrying.',
      )
    try {
      next = stageFragment(current, result, {
        aliases,
        autoPlaced,
        originalNodes: original.nodes,
        originalEdges: original.edges,
        isChatflow,
        origin: point,
        tools: tools ?? [],
        defaults: nodesMap,
        available,
        validate: validateGraphConnection,
      })
    } catch (cause) {
      if (!final && cause instanceof ApplyError) return
      throw cause
    }
    commit(next)
    return next
  }

  function commit(next: ReturnType<typeof stageFragment>) {
    const current = graph.getState()
    if (!current.applyGraphEdit(next.nodes, next.edges))
      throw new ApplyError(
        'Collaborative editor rejected the edit. Check the edit lock before retrying.',
      )
    saveStateToHistory(WorkflowHistoryEvent.NodeChange)
    const survivors = new Set(next.nodes.map((n) => n.id))
    for (const node of current.nodes)
      if (!survivors.has(node.id)) void deleteNodeInspectorVars?.(node.id)
    void handleSyncWorkflowDraft()
  }

  function confirmRoute() {
    if (!suggestion || !origin) return
    setSuggestion(undefined)
    const current = graph.getState()
    if (!isEqual(current.edges, suggestion.edges) || !isEqual(current.nodes, suggestion.nodes)) {
      setApplyError('Canvas changed. Recheck the branch and its references before repairing.')
      return
    }
    try {
      apply(
        { model: '', provider: '', plan: { operations: suggestion.repair.operations } },
        origin,
        suggestion,
        new Map(),
        new Set(),
        true,
      )
      close()
    } catch (cause) {
      if (cause instanceof ApplyError) setApplyError(cause.message)
    }
  }

  return (
    <div
      className={`absolute inset-0 ${styles.surface}`}
      style={
        marker && ({ '--point-x': `${marker.x}px`, '--point-y': `${marker.y}px` } as CSSProperties)
      }
    >
      <button
        type="button"
        aria-label={instruction}
        className={`absolute inset-0 touch-none select-none ${phase === 'ready' && !marker ? pickerCursor : phase === 'speaking' || phase === 'starting' ? 'cursor-none' : 'cursor-default'}`}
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
      {marker && !composing && (voiceEnabled || phase !== 'ready') && (
        <Signal phase={phase} recorderRef={recorderRef} onCancel={cancelTask} />
      )}
      {phase === 'planning' && activity && <Activity activity={activity} />}
      {processing && (
        <span className="sr-only" role="status">
          {phase === 'planning'
            ? t(($) => $.loading, { ns: 'common' })
            : t(($) => $['voiceInput.converting'], { ns: 'common' })}
        </span>
      )}
      {!composing && !processing && (
        <div
          className={`absolute ${marker && marker.y < 144 ? 'bottom-16' : 'top-16'} left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-full border border-divider-subtle bg-components-panel-bg py-1.5 ps-4 pe-2 text-text-primary shadow-lg`}
        >
          <div className="flex items-center gap-2 system-sm-medium" role="status">
            <span
              className={`${recording ? 'i-ri-mic-line' : 'i-ri-sparkling-2-fill'} size-5 text-text-accent`}
              aria-hidden="true"
            />
            {phase === 'ready' ? instruction : t(($) => $[`voiceInput.${phase}`], { ns: 'common' })}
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
            <span
              className={`${dictating ? 'i-ri-mic-line' : 'i-ri-sparkling-2-fill'} size-5 text-text-accent`}
              aria-hidden="true"
            />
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
              <div
                role="alert"
                className="system-sm-regular wrap-anywhere whitespace-pre-wrap text-text-secondary"
              >
                {suggestion?.repair.route ?? applyError}
              </div>
              {suggestion && (
                <Button size="sm" variant="primary" type="button" onClick={confirmRoute}>
                  {suggestion.repair.operations.some((op) => op.kind === 'delete')
                    ? `${t(($) => $['operation.delete'], { ns: 'common' })}: ${suggestion.nodes.find((n) => n.id === suggestion.repair.operations[0]?.id)?.data.title}`
                    : t(($) => $['operation.confirm'], { ns: 'common' })}
                </Button>
              )}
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
          <div className="flex flex-wrap items-center justify-end gap-2">
            {phase === 'review' && !followingUp && !applyError && (
              <EffortSelect preference={effortAtom} />
            )}
            {followingUp && !applyError && (voiceEnabled || dictating) && (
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
                ? t(($) => $['pointAndTalk.stop'], { ns: 'workflow' })
                : t(($) => $['operation.cancel'], { ns: 'common' })}
            </Button>
            {!dictating && (
              <Button
                size="sm"
                variant={suggestion ? 'secondary' : 'primary'}
                disabled={!text.trim()}
                type="submit"
              >
                {applyError
                  ? t(($) => $['pointAndTalk.repair'], { ns: 'workflow' })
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
