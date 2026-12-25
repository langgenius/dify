import type {
  ClarificationTurn,
  FragmentDependency,
} from '@dify/contracts/api/console/apps/types.gen'
import type { XYPosition } from 'reactflow'
import type { Edge, Node, ToolWithProvider } from '../types'
import { useDirection } from '@langgenius/dify-ui/direction-provider'
import { isEqual } from 'es-toolkit/predicate'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useReactFlow, useStoreApi } from 'reactflow'
import { v4 as uuid } from 'uuid'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { useWorkflowStore } from '../store/workflow'
import { createActivity } from './activity-buffer'
import {
  ApplyError,
  editFocus,
  EditSuggestion,
  privateDraft,
  renderChanges,
  snapshotCanvas,
} from './fragment'
import { useEffortValue } from './preference'
import { useGraphEdit } from './use-graph-edit'
import { useRecording } from './use-recording'

export type Props = {
  appId: string
  voiceEnabled: boolean
  tools?: ToolWithProvider[]
  close: () => void
}
export type Phase = 'ready' | 'starting' | 'speaking' | 'converting' | 'planning' | 'review'
export function useSession({
  appId,
  tools,
  close,
  offerInstall,
}: Props & { offerInstall: (dependencies: FragmentDependency[]) => void }) {
  const { t } = useTranslation(['workflow', 'workflowGenerator', 'modelProvider'])
  const describeError = useRequestErrorDescriber()
  const { getViewport, setViewport } = useReactFlow()
  const flowStore = useStoreApi()
  const workflowStore = useWorkflowStore()
  const direction = useDirection()
  const { graph, nodesMap, available, apply, commit, commitVariables, checkEditable } =
    useGraphEdit(tools)
  const effort = useEffortValue() ?? 'low'
  const [phase, setPhase] = useState<Phase>('ready')
  const [activity, setActivity] = useState<ReturnType<typeof createActivity>>()
  const [origin, setOrigin] = useState<XYPosition>()
  const [text, setText] = useState('')
  const [turns, setTurns] = useState<{ id: string; turn: ClarificationTurn }[]>([])
  const followingUp = turns.length > 0
  const [error, setError] = useState('')
  const [applyError, setApplyError] = useState('')
  const [suggestion, setSuggestion] = useState<{
    repair: EditSuggestion
    nodes: Node[]
    edges: Edge[]
  }>()
  const repairContextRef = useRef('')
  const [marker, setMarker] = useState<XYPosition>()
  const sessionRef = useRef<AbortController | null>(null)
  const params = { app_id: appId }
  const recording = useRecording({
    appId,
    origin,
    sessionRef,
    setPhase,
    setError,
    setText,
    plan,
  })
  const cancelTask = () => {
    sessionRef.current?.abort()
    close()
  }
  useEffect(() => () => sessionRef.current?.abort(), [])

  async function plan(instruction: string, point = origin, diagnostic = '') {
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
      const { environmentVariables, conversationVariables } = workflowStore.getState()
      const variableContext = { environmentVariables, conversationVariables }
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
            draft: privateDraft(original, nodesMap, variableContext, tools),
            ...snapshotCanvas(original, point, variableContext),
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
          const hasGraphDelta = Boolean(
            delta.nodes.length ||
            delta.removed.length ||
            delta.links.length ||
            delta.unlinked.length ||
            delta.placements.length,
          )
          const hasVarDelta = Boolean(
            delta.environment_variables?.length || delta.conversation_variables?.length,
          )
          if (hasGraphDelta || hasVarDelta) {
            try {
              checkEditable()
              const render = () =>
                hasGraphDelta
                  ? renderChanges(graph.getState(), baseline, delta, point, nodesMap)
                  : undefined
              let next = render()
              if (hasVarDelta) {
                await commitVariables(appId, delta)
                if (request.signal.aborted) return
                // The canvas can change while variables are saved.
                checkEditable()
                next = render()
              }
              if (next) {
                commit(next)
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
              }
              applied += 1
            } catch (cause) {
              setApplyError(
                cause instanceof ApplyError
                  ? cause.message
                  : t(($) => $['pointAndTalk.renderFailed'], { ns: 'workflow' }),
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
                  : t(($) => $['pointAndTalk.graphFailed'], { ns: 'workflow' }),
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

  function confirmRoute() {
    if (!suggestion || !origin) return
    setSuggestion(undefined)
    const current = graph.getState()
    if (!isEqual(current.edges, suggestion.edges) || !isEqual(current.nodes, suggestion.nodes)) {
      setApplyError(t(($) => $['pointAndTalk.changed'], { ns: 'workflow' }))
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

  return {
    phase,
    setPhase,
    marker,
    setMarker,
    origin,
    setOrigin,
    activity,
    text,
    setText,
    turns,
    followingUp,
    error,
    setError,
    applyError,
    suggestion,
    confirmRoute,
    cancelTask,
    plan,
    ...recording,
  }
}
export type Session = ReturnType<typeof useSession>
