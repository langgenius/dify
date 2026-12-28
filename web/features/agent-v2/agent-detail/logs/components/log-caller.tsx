import type { ConsoleCallLogsResponse } from '@dify/contracts/api/console/agent/types.gen'
import { zCallLogLocation } from '@dify/contracts/api/console/agent/zod.gen'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { getCallerLogHref } from '@/features/logs/agent-log-location'

export function AgentLogCaller({
  response,
  messageId,
  name,
}: {
  response?: ConsoleCallLogsResponse
  messageId: string
  name?: string | null
}) {
  const { t } = useTranslation(['agentV2'])
  // Older Console contracts omit caller_location. Validate the optional field
  // with the existing generated location schema before offering a return link.
  const caller =
    response && 'caller_location' in response
      ? zCallLogLocation.safeParse(response.caller_location).data
      : undefined
  const href = caller && getCallerLogHref(caller, messageId)
  const label = name?.trim()
    ? t(($) => $['agentDetail.logs.table.calledBy'], { name })
    : t(($) => $['agentDetail.logs.table.subagent'])
  return (
    <div className="shrink-0 truncate px-3 py-1 system-xs-medium text-text-secondary">
      {href ? <TextLink href={href}>{label}</TextLink> : label}
    </div>
  )
}
