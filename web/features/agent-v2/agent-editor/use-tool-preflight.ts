import type { AgentComposerValidateResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentSoulConfigFormState } from '../agent-composer/form-state'
import type { ToolProblem } from '@/app/components/tools/utils/agent-settings'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { useToolIssueMessage } from '@/app/components/tools/utils/agent-settings'
import { toast } from '@/app/notifications'
import { getErrorMessage } from '@/utils/error-message'
import { agentComposerToolPresentationIdentitiesAtom } from '../agent-composer/store-modules/tools'
import {
  getAgentToolPublishIssue,
  useAgentToolPresentation,
  useAgentToolProviderCatalog,
} from './tool-provider-catalog'

const serverProblems: Record<string, ToolProblem> = {
  agent_tool_declaration_not_found: 'providerUnavailable',
  agent_tool_config_invalid: 'invalid',
  agent_tool_action_not_found: 'unavailable',
  agent_tool_catalog_unavailable: 'retry',
  agent_tool_name_duplicated: 'duplicate',
  agent_tool_knowledge_space_required: 'knowledge',
  agent_tool_runtime_parameter_missing: 'missing',
  agent_tool_parameter_unsupported: 'unsupported',
  agent_tool_no_options: 'noOptions',
  agent_tool_option_invalid: 'invalidOption',
  agent_tool_default_invalid: 'invalidDefault',
  agent_tool_selector_invalid: 'missing',
}

export function useToolPreflight() {
  const tools = useAtomValue(agentComposerToolPresentationIdentitiesAtom)
  const catalog = useAgentToolProviderCatalog()
  const { toolDisplayNameById } = useAgentToolPresentation(tools, catalog)
  const { t } = useTranslation(['workflow'])
  const messageFor = useToolIssueMessage()

  return async (
    draft: AgentSoulConfigFormState,
    validate: () => Promise<AgentComposerValidateResponse>,
  ) => {
    const issue = getAgentToolPublishIssue(draft.tools, catalog, draft)
    if (issue) {
      const name = toolDisplayNameById.get(issue.tool.id) ?? issue.tool.name
      if (issue.type === 'uninstalled') {
        toast.error(
          t(($) => $['nodes.agent.toolNotInstallTooltip'], { ns: 'workflow', tool: name }),
        )
      } else if (issue.type === 'unauthorized') {
        toast.error(
          t(($) => $['nodes.agent.toolNotAuthorizedTooltip'], { ns: 'workflow', tool: name }),
        )
      } else {
        toast.error([name, issue.actionName, messageFor(issue)].filter(Boolean).join(' · '))
      }
      document.getElementById(`agent-tool-${issue.tool.id}`)?.focus()
      return false
    }
    if (
      !draft.tools.some(
        (tool) =>
          tool.kind === 'provider' && tool.actions.some((action) => action.enabled !== false),
      )
    )
      return true

    try {
      const result = await validate()
      const failure = result.tool_issues?.find((item) => item.severity === 'error')
      if (failure) {
        const type =
          failure.code === 'agent_tool_no_options' && failure.provider_id === 'audio'
            ? 'audio'
            : serverProblems[failure.code]
        const message = type ? messageFor({ type }) : failure.remediation
        toast.error([failure.tool_name, failure.parameter, message].filter(Boolean).join(' · '))
        document.getElementById(`agent-tool-${failure.provider_id}`)?.focus()
        return false
      }
      if (result.result !== 'success') {
        toast.error(messageFor({ type: 'retry' }))
        return false
      }
      return true
    } catch (error) {
      toast.error(getErrorMessage(error) ?? messageFor({ type: 'retry' }))
      return false
    }
  }
}
