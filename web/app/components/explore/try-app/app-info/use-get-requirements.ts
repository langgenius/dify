import type {
  AgentAppComposerResponse,
  TrialAppDetailResponse,
} from '@dify/contracts/api/console/trial-apps/types.gen'
import type { AgentTool } from '@/types/app'
import { useQuery } from '@tanstack/react-query'
import uniqBy from 'es-toolkit/compat/uniqBy'
import { BlockEnum } from '@/app/components/workflow/types'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import { consoleQuery } from '@/service/console'

type Params = {
  appDetail: TrialAppDetailResponse
  appId: string
  agentComposer?: AgentAppComposerResponse
}

type RequirementItem = {
  key: string
  name: string
  iconUrl: string
  category: ProviderType
}

type ProviderType = 'model' | 'tool'

type ProviderInfo = {
  organization: string
  providerName: string
}

const PROVIDER_PLUGIN_ALIASES: Record<ProviderType, Record<string, string>> = {
  model: {
    google: 'gemini',
  },
  tool: {
    stepfun: 'stepfun_tool',
    jina: 'jina_tool',
    siliconflow: 'siliconflow_tool',
    gitee_ai: 'gitee_ai_tool',
  },
}

const parseProviderId = (providerId: string): ProviderInfo | null => {
  const segments = providerId.split('/').filter(Boolean)
  if (!segments.length) return null

  if (segments.length === 1) {
    return {
      organization: 'langgenius',
      providerName: segments[0]!,
    }
  }

  return {
    organization: segments[0]!,
    providerName: segments[1]!,
  }
}

const getPluginName = (providerName: string, type: ProviderType) => {
  return PROVIDER_PLUGIN_ALIASES[type][providerName] || providerName
}

const getProviderIcon = (providerId: string, category: ProviderType) => {
  const parsed = parseProviderId(providerId)
  return parsed
    ? getMarketplacePluginIconUrl(
        `${parsed.organization}/${parsed.organization === 'langgenius' ? getPluginName(parsed.providerName, category) : parsed.providerName}`,
      )
    : ''
}

const modelRequirement = (name: string, provider: string): RequirementItem => ({
  key: JSON.stringify(['model', provider, name]),
  name,
  category: 'model',
  iconUrl: getProviderIcon(provider, 'model'),
})

type ToolReference = {
  provider_type?: string
  provider_id?: string | null
  provider?: string | null
  plugin_id?: string | null
  tool_name?: string | null
}

const toolRequirement = (name: string, tool: ToolReference): RequirementItem => {
  const provider = tool.provider_id || tool.provider || tool.plugin_id || ''
  const packageId = tool.plugin_id || provider
  const type = tool.provider_type
  const publicProvider =
    type === 'builtin' || type === 'plugin' || (!type && packageId.includes('/'))
  return {
    key: JSON.stringify(['tool', type, provider, tool.tool_name || name]),
    name,
    category: 'tool',
    iconUrl: publicProvider ? getProviderIcon(packageId, 'tool') : '',
  }
}

const isRecord = (value: unknown): value is Record<string, unknown> => {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

const getGraphNodes = (graph: unknown): unknown[] => {
  if (!isRecord(graph) || !Array.isArray(graph.nodes)) return []

  return graph.nodes
}

const isAgentTool = (value: unknown): value is AgentTool => {
  if (!isRecord(value)) return false

  return (
    typeof value.provider_id === 'string' &&
    typeof value.tool_label === 'string' &&
    value.enabled === true
  )
}

const hasLLMRequirementData = (
  value: unknown,
): value is { model: { name: string; provider: string } } => {
  if (!isRecord(value) || !isRecord(value.model)) return false

  return typeof value.model.name === 'string' && typeof value.model.provider === 'string'
}

const hasToolRequirementData = (
  value: unknown,
): value is { provider_id: string; tool_label: string } & ToolReference => {
  if (!isRecord(value)) return false

  return (
    typeof value.provider_id === 'string' &&
    typeof value.tool_label === 'string' &&
    (value.provider_type === undefined || typeof value.provider_type === 'string') &&
    (value.tool_name == null || typeof value.tool_name === 'string') &&
    (value.plugin_id == null || typeof value.plugin_id === 'string')
  )
}

const useGetRequirements = ({ appDetail, appId, agentComposer }: Params) => {
  const isBasic = ['chat', 'completion', 'agent-chat'].includes(appDetail.mode)
  const isAgent = appDetail.mode === 'agent-chat'
  const isAdvanced = !isBasic && appDetail.mode !== 'agent'
  const { data: flowData } = useQuery(
    consoleQuery.trialApps.byAppId.workflows.get.queryOptions({
      input: { params: { app_id: appId } },
      enabled: isAdvanced,
    }),
  )

  const requirements: RequirementItem[] = []
  if (appDetail.mode === 'agent' && agentComposer) {
    const agentModel = agentComposer.agent_soul.model
    if (agentModel) requirements.push(modelRequirement(agentModel.model, agentModel.plugin_id))
    for (const tool of agentComposer.agent_soul.tools?.dify_tools ?? []) {
      const name =
        tool.name || tool.tool_name || tool.provider || tool.provider_id || tool.plugin_id
      if (tool.enabled !== false && name) requirements.push(toolRequirement(name, tool))
    }
  }
  const modelConfig = appDetail.model_config
  const model = modelConfig?.model
  if (isBasic && model) {
    const modelProvider = model.provider
    const name = model.provider.split('/').pop() || ''
    requirements.push(modelRequirement(name, modelProvider))
  }
  if (isAgent && modelConfig?.agent_mode?.tools) {
    requirements.push(
      ...modelConfig.agent_mode.tools
        .filter(isAgentTool)
        .map((tool) => toolRequirement(tool.tool_label, tool)),
    )
  }
  const nodes = getGraphNodes(flowData?.graph)
  if (isAdvanced && nodes.length > 0) {
    requirements.push(
      ...nodes.flatMap((node) => {
        const data = isRecord(node) && isRecord(node.data) ? node.data : null
        if (data?.type !== BlockEnum.LLM || !hasLLMRequirementData(data)) return []

        return [modelRequirement(data.model.name, data.model.provider)]
      }),
    )

    requirements.push(
      ...nodes.flatMap((node) => {
        const data = isRecord(node) && isRecord(node.data) ? node.data : null
        if (data?.type !== BlockEnum.Tool || !hasToolRequirementData(data)) return []

        return [toolRequirement(data.tool_label, data)]
      }),
    )
  }

  const uniqueRequirements = uniqBy(requirements, 'key')

  return {
    requirements: uniqueRequirements,
  }
}

export default useGetRequirements
