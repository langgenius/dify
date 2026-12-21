import type {
  CallLogLocation,
  NativeCallLogResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import { parseAsString } from 'nuqs'
import { validate as isUuid } from 'uuid'

export const agentLogLocationParsers = {
  conversation_id: parseAsString,
  message_id: parseAsString,
  surface: parseAsString,
}

export function matchesAgentLogTarget(
  target: NativeCallLogResponse | null | undefined,
  agentId: string,
  conversationId: string,
  messageId: string,
) {
  return (
    target?.agent_id === agentId &&
    target.conversation_id === conversationId &&
    target.message_id === messageId
  )
}

export function getAgentLogHref(
  location: NativeCallLogResponse | CallLogLocation | null | undefined,
) {
  if (!location) return
  const { agent_id, conversation_id, message_id } = location
  if (
    !agent_id ||
    !conversation_id ||
    !message_id ||
    !isUuid(agent_id) ||
    !isUuid(conversation_id) ||
    !isUuid(message_id)
  )
    return
  const params = new URLSearchParams({ conversation_id, message_id })
  if ('surface' in location) {
    if (location.surface === 'agent_app') params.set('surface', location.surface)
    else if (location.surface !== 'native_agent') return
  }
  return `/agents/${encodeURIComponent(agent_id)}/logs?${params}`
}

export const workflowCallParsers = {
  workflow_run_id: parseAsString,
  node_execution_id: parseAsString,
  call_id: parseAsString,
}

export function getCallerLogHref(caller: CallLogLocation, messageId: string) {
  const { app_id, workflow_run_id, node_execution_id, call_id } = caller
  if (call_id !== messageId || !isUuid(call_id)) return
  if (caller.surface !== 'workflow') return getAgentLogHref(caller)
  if (
    !app_id ||
    !workflow_run_id ||
    !node_execution_id ||
    !isUuid(app_id) ||
    !isUuid(workflow_run_id) ||
    !isUuid(node_execution_id)
  )
    return
  const params = new URLSearchParams({ workflow_run_id, node_execution_id, call_id })
  return `/app/${app_id}/logs?${params}`
}
