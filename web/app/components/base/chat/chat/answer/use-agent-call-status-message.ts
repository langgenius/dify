import type { ConsoleCallLogDetail } from '@dify/contracts/api/console/agent/types.gen'
import { useTranslation } from 'react-i18next'
import { readTextField } from './agent-call-presentation'

export function useAgentCallStatusMessage(call: ConsoleCallLogDetail, visibleName?: string) {
  const { t } = useTranslation(['agentV2'])
  if (call.status === 'succeeded') return undefined

  const message = readTextField(call, 'status_message')?.trim()
  if (call.status !== 'not_executed')
    return message || (call.status === 'failed' ? call.error_message : undefined)

  // Unstarted calls have no admitted target snapshot. Only use a name the viewer can read.
  const name =
    visibleName?.trim() || t(($) => $['agentDetail.configure.answer.call.notExecuted.target'])
  switch (call.status_details.reason) {
    case 'disabled':
      return t(($) => $['agentDetail.configure.answer.call.notExecuted.disabled'], { name })
    case 'deleted':
      return t(($) => $['agentDetail.configure.answer.call.notExecuted.deleted'], { name })
    case 'forbidden':
      return t(($) => $['agentDetail.configure.answer.call.notExecuted.forbidden'])
    case 'not_connected':
      return t(($) => $['agentDetail.configure.answer.call.notExecuted.notConnected'], { name })
    default:
      return message && message !== 'The Agent did not start.'
        ? message
        : t(($) => $['agentDetail.configure.answer.call.notExecuted.notStarted'])
  }
}
