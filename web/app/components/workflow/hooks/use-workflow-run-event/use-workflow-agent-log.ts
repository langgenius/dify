import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/apps/types.gen'
import type { Emoji } from '@/app/components/tools/types'
import type { AgentLogItem, AgentLogStreamData, NodeTracing } from '@/types/workflow'
import { zConsoleCallLogDetail } from '@dify/contracts/api/console/apps/zod.gen'
import { produce } from 'immer'
import { useCallback } from 'react'
import { z } from 'zod'
import { useWorkflowStore } from '@/app/components/workflow/store/workflow'
import { isPendingCall } from '../preview-call-status'

// Live files can lack viewer permissions. Keep the call and defer those files to the detail query.
const liveCallSchema = zConsoleCallLogDetail.extend({
  files: zConsoleCallLogDetail.shape.files.catch(undefined),
  status_message: z.string().nullish(),
})

const isEmoji = (value: unknown): value is Emoji =>
  typeof value === 'object' &&
  value !== null &&
  typeof (value as Emoji).content === 'string' &&
  typeof (value as Emoji).background === 'string'

const agentLogMetadata = (
  metadata: Record<string, unknown> | undefined,
): AgentLogItem['metadata'] => {
  if (!metadata) return undefined
  const narrowed: NonNullable<AgentLogItem['metadata']> = {}
  if (typeof metadata.elapsed_time === 'number') narrowed.elapsed_time = metadata.elapsed_time
  if (typeof metadata.provider === 'string') narrowed.provider = metadata.provider
  if (typeof metadata.icon === 'string' || isEmoji(metadata.icon)) narrowed.icon = metadata.icon
  if (typeof metadata.agent_node_version === 'string')
    narrowed.agent_node_version = metadata.agent_node_version
  if (typeof metadata.kind === 'string') narrowed.kind = metadata.kind
  return Object.keys(narrowed).length > 0 ? narrowed : undefined
}

const agentLogItemFromStream = (data: AgentLogStreamData): AgentLogItem => ({
  node_execution_id: data.node_execution_id,
  message_id: data.id,
  node_id: data.node_id,
  parent_id: data.parent_id ?? undefined,
  label: data.label,
  data: data.data,
  error: data.error ?? undefined,
  status: data.status,
  metadata: agentLogMetadata(data.metadata),
})

export function needsCallConfirmation(call: ConsoleCallLogDetail) {
  const status = call.status_details.lifecycle_status
  return (
    status === 'queued' ||
    status === 'dispatching' ||
    status === 'running' ||
    status === 'stop_unconfirmed'
  )
}

function recordSubagentCall(trace: NodeTracing, snapshot: ConsoleCallLogDetail) {
  // Chatflow snapshots copy each trace shallowly. Keep earlier frames' call arrays intact.
  const calls = [...(trace.subagentCalls ?? [])]
  const index = calls.findIndex((call) => call.call_id === snapshot.call_id)
  const current = calls[index]

  // Replay and the original stream can deliver the same call out of order.
  // Merge missing exchanges, but never roll a confirmed outcome back to a pending one.
  const keepCurrent =
    current &&
    isPendingCall(snapshot) &&
    (!needsCallConfirmation(current) ||
      (current.status === 'stop_unconfirmed' && snapshot.status !== 'stop_unconfirmed'))
  if (keepCurrent && !snapshot.messages?.length) return

  // Each frame carries the messages committed since its last cursor.
  const messages = new Map(current?.messages?.map((message) => [message.sequence, message]))
  for (const message of snapshot.messages ?? []) {
    if (!keepCurrent || !messages.has(message.sequence)) messages.set(message.sequence, message)
  }
  if (keepCurrent && messages.size === current.messages?.length) return
  const call = {
    ...(keepCurrent ? current : snapshot),
    task_name:
      keepCurrent || snapshot.task_name === undefined ? current?.task_name : snapshot.task_name,
    ...(current?.status === snapshot.status &&
      'status_message' in current &&
      !('status_message' in snapshot) && { status_message: current.status_message }),
    messages: [...messages.values()].sort((first, second) => first.sequence - second.sequence),
  }
  if (current) calls[index] = call
  else calls.push(call)
  trace.subagentCalls = calls
}

export function recordAgentTraceLog(tracing: NodeTracing[] | undefined, data: AgentLogStreamData) {
  const trace = tracing?.find(
    (node) => (node.node_execution_id ?? node.id) === data.node_execution_id,
  )
  if (!trace) return

  if (data.metadata?.type === 'agent_call') {
    const snapshot = liveCallSchema.safeParse(data.data)
    if (snapshot.success) recordSubagentCall(trace, snapshot.data)
    return
  }

  const existing = trace.execution_metadata?.agent_log
  if (existing && !Array.isArray(existing)) return

  const item = agentLogItemFromStream(data)
  const logs = [...(existing ?? [])]
  const index = logs.findIndex((log) => log.message_id === item.message_id)
  const current = logs[index]
  if (current) logs[index] = { ...current, ...item }
  else logs.push(item)

  trace.execution_metadata = { ...trace.execution_metadata, agent_log: logs }
}

export const useWorkflowAgentLog = () => {
  const workflowStore = useWorkflowStore()

  const handleWorkflowAgentLog = useCallback(
    (params: { data: AgentLogStreamData }) => {
      const { data } = params
      const { workflowRunningData, setWorkflowRunningData } = workflowStore.getState()
      if (!workflowRunningData) return

      const next = produce(workflowRunningData, (draft) => {
        recordAgentTraceLog(draft.tracing, data)
      })
      if (next !== workflowRunningData) setWorkflowRunningData(next)
    },
    [workflowStore],
  )

  return {
    handleWorkflowAgentLog,
  }
}
