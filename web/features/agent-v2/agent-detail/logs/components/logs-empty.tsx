import { useAgentPermissions } from '@/features/agent-v2/permissions'
import { LogEmptyState } from '@/features/logs/log-empty-state'
import { getAgentDetailPath } from '../../routes'
import { getAgentWebAppUrl, useWebAppAccessPermission } from '../../web-app-access'

export function AgentLogsEmpty({ agentId }: { agentId: string }) {
  const { agentQuery, canViewAccessPoint } = useAgentPermissions(agentId)
  const agent = canViewAccessPoint && agentQuery.isSuccess ? agentQuery.data : undefined
  const webApp = agent?.access_ready && agent.enable_site ? agent : undefined
  const { noAccessPermission } = useWebAppAccessPermission(webApp)

  return (
    <LogEmptyState
      kind="agent"
      webAppUrl={noAccessPermission ? undefined : getAgentWebAppUrl(webApp)}
      accessUrl={agent ? getAgentDetailPath(agentId, 'access') : undefined}
    />
  )
}
