import type { CommonNodeType } from '../types'
import { useQuery } from '@tanstack/react-query'
import { CollectionType } from '@/app/components/tools/types'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { isQuotaLockedConsoleResource } from '@/features/subscription-downgrade/locked-resource-error'
import { consoleQuery } from '@/service/console'
import { matchesProviderReference } from '@/utils/provider-reference'
import { useAgentRosterDetail } from '../nodes/agent-v2/hooks'
import { isAgentV2NodeData } from '../nodes/agent-v2/types'
import { BlockEnum } from '../types'

export function useNodePlanDisabled(data: CommonNodeType) {
  const isWorkflowTool =
    data.type === BlockEnum.Tool && data.provider_type === CollectionType.workflow
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: isWorkflowTool,
      select: selectToolsWithProvider,
    }),
  )
  const rosterAgentId =
    isAgentV2NodeData(data) && data.agent_binding?.binding_type === 'roster_agent'
      ? data.agent_binding.agent_id
      : undefined
  const { error } = useAgentRosterDetail(rosterAgentId)

  if (isWorkflowTool) {
    const provider = workflowTools?.find((tool) => matchesProviderReference(tool, data.provider_id))
    return provider?.workflow_app_status === 'disabled'
  }
  return !!rosterAgentId && isQuotaLockedConsoleResource(error) && error.code === 'agent_disabled'
}
