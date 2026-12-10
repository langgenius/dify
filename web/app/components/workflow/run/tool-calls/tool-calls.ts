import type { ToolCallLimitMetadata } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentLogItem, NodeTracing } from '@/types/workflow'
import { zToolCallLimitMetadata } from '@dify/contracts/api/console/agent/zod.gen'
import { BlockEnum } from '@/app/components/workflow/types'

export type ToolCallData = {
  tool_input: string
  tool_output: string
  tool_input_truncated: boolean
  tool_output_truncated: boolean
  call_limit: ToolCallLimitMetadata | null
}

const asRecord = (value: unknown): Record<string, unknown> | undefined =>
  typeof value === 'object' && value !== null ? (value as Record<string, unknown>) : undefined

const asString = (value: unknown) => (typeof value === 'string' ? value : '')

/** Live runs stream tool snapshots as an array; saved runs keep them under `action_logs`. */
export function getToolCalls(nodeInfo: NodeTracing): AgentLogItem[] {
  if (nodeInfo.node_type !== BlockEnum.AgentV2) return []
  const agentLog = nodeInfo.execution_metadata?.agent_log
  if (Array.isArray(agentLog)) return agentLog.filter((log) => log.metadata?.kind === 'tool')
  return agentLog?.action_logs ?? []
}

export function isToolCallHistoryPartial(nodeInfo: NodeTracing) {
  const agentLog = nodeInfo.execution_metadata?.agent_log
  return !Array.isArray(agentLog) && !!agentLog?.action_logs_truncated
}

export function getToolCallData(toolCall: AgentLogItem): ToolCallData {
  const data = asRecord(toolCall.data)
  const callLimit = zToolCallLimitMetadata.safeParse(data?.call_limit)
  return {
    tool_input: asString(data?.tool_input),
    tool_output: asString(data?.tool_output),
    tool_input_truncated: data?.tool_input_truncated === true,
    tool_output_truncated: data?.tool_output_truncated === true,
    call_limit: callLimit.success ? callLimit.data : null,
  }
}

export const isToolCallRunning = (status: string) => status === 'started' || status === 'running'
