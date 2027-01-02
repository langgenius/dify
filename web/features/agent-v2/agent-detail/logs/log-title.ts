import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { TFunction } from 'i18next'

export function getAgentLogTitle(
  log: Pick<AgentLogConversationItemResponse, 'title' | 'is_sub_agent' | 'caller_agent_name'>,
  t: TFunction<['agentV2']>,
) {
  if (!log.is_sub_agent || log.title?.trim()) return log.title

  const name = log.caller_agent_name?.trim()
  return name
    ? t(($) => $['agentDetail.logs.table.calledBy'], { name })
    : t(($) => $['agentDetail.logs.table.subagent'])
}
