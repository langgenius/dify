import type { CallLogSummary, PreviewCallStatus } from '@dify/contracts/api/console/apps/types.gen'
import type { NodeTracing } from '@/types/workflow'
import { BlockEnum } from '../types'

// Graph events may use compact UUIDs while the persisted execution uses hyphens.
export function normalizeId(value: string) {
  return /^[\da-f]{8}-?[\da-f]{4}-?[\da-f]{4}-?[\da-f]{4}-?[\da-f]{12}$/i.test(value)
    ? value.replaceAll('-', '').toLowerCase()
    : value
}

function isPending(status: PreviewCallStatus['status'], confirmedAt?: string | null) {
  return (
    status !== 'succeeded' &&
    status !== 'failed' &&
    status !== 'not_executed' &&
    !(status === 'stopped' && confirmedAt)
  )
}

export function isPendingCall(call: CallLogSummary) {
  return isPending(call.status_details.lifecycle_status, call.status_details.stop_confirmed_at)
}

type CallUpdate = Pick<
  PreviewCallStatus,
  'status' | 'stop_confirmed_at' | 'stop_requested_at' | 'terminal_at'
>

export function mergeCallStatus<T extends CallLogSummary>(
  call: T,
  update: CallUpdate | undefined,
): T {
  if (!update || !isPendingCall(call)) return call
  const { status, stop_requested_at, stop_confirmed_at, terminal_at } = update
  if (
    isPending(status, stop_confirmed_at) &&
    (status !== 'outcome_unknown' || call.status === status)
  )
    return call

  return {
    ...call,
    status,
    // A message from the live stream can still describe the previous, unconfirmed stop.
    ...('status_message' in call && { status_message: undefined }),
    status_details: {
      ...call.status_details,
      lifecycle_status: status,
      stop_requested_at,
      stop_confirmed_at,
      terminal_at,
    },
  }
}

export function* previewTraces(tracing?: NodeTracing[]): Generator<NodeTracing> {
  for (const trace of tracing ?? []) {
    yield trace
    for (const group of trace.details ?? []) yield* previewTraces(group)
    if (trace.retryDetail) yield* previewTraces(trace.retryDetail)
    if (trace.parallelDetail?.children) yield* previewTraces(trace.parallelDetail.children)
  }
}

function isStoppedAgent(trace: NodeTracing) {
  return (
    (trace.node_type === BlockEnum.Agent || trace.node_type === BlockEnum.AgentV2) &&
    (trace.status === 'stopped' || trace.status === 'stop_unconfirmed')
  )
}

export function hasPendingPreviewCalls(tracing: NodeTracing[] | undefined, draft: boolean) {
  for (const trace of previewTraces(tracing)) {
    if (trace.subagentCalls?.some(isPendingCall)) return true
    // The draft log may contain direct children that never arrived over SSE.
    if (draft && isStoppedAgent(trace) && !trace.previewCallStatuses) return true
    if (
      trace.previewCallStatuses &&
      Object.values(trace.previewCallStatuses).some((item) =>
        isPending(item.status, item.stop_confirmed_at),
      )
    )
      return true
  }
  return false
}

function executionKey(nodeId: string, executionId: string) {
  return `${nodeId}:${normalizeId(executionId)}`
}

// The caller scopes each page to one run. A canvas node can have several attempts.
export function indexCallStatuses(items: PreviewCallStatus[]) {
  const executions = new Map<string, Map<string, PreviewCallStatus>>()
  for (const item of items) {
    for (const id of [item.node_execution_id, item.graph_node_execution_id]) {
      if (!id) continue
      const key = executionKey(item.node_id, id)
      const calls = executions.get(key) ?? new Map<string, PreviewCallStatus>()
      calls.set(normalizeId(item.call_id), item)
      executions.set(key, calls)
    }
  }
  return (trace: NodeTracing) =>
    executions.get(executionKey(trace.node_id, trace.id)) ??
    (trace.node_execution_id
      ? executions.get(executionKey(trace.node_id, trace.node_execution_id))
      : undefined)
}

export type CallStatusLookup = ReturnType<typeof indexCallStatuses>

export function applyCallStatuses(
  tracing: NodeTracing[] | undefined,
  lookup: CallStatusLookup,
  draft = false,
) {
  for (const trace of previewTraces(tracing)) {
    const updates = lookup(trace)
    if (draft && (updates || isStoppedAgent(trace))) {
      const statuses = (trace.previewCallStatuses ??= {})
      for (const [id, update] of updates ?? []) {
        const current = statuses[id]
        if (
          !current ||
          (isPending(current.status, current.stop_confirmed_at) &&
            (current.status !== update.status ||
              current.stop_confirmed_at !== update.stop_confirmed_at))
        )
          statuses[id] = update
      }
    }
    if (!updates || !trace.subagentCalls) continue
    for (const [index, call] of trace.subagentCalls.entries()) {
      const update = updates.get(normalizeId(call.call_id))
      if (update) trace.subagentCalls[index] = mergeCallStatus(call, update)
    }
  }
}
