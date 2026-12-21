import type { NativeCallLogResponse } from '@dify/contracts/api/console/agent/types.gen'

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
