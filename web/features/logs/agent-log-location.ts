import type { NativeCallLogResponse } from '@dify/contracts/api/console/agent/types.gen'
import { parseAsString } from 'nuqs'
import { validate as isUuid } from 'uuid'

export const agentLogLocationParsers = {
  conversation_id: parseAsString,
  message_id: parseAsString,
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

export function getAgentLogHref(location: NativeCallLogResponse | null | undefined) {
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
  return `/agents/${encodeURIComponent(agent_id)}/logs?${params}`
}
