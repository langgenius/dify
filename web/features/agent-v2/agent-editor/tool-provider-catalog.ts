'use client'

import type { MarketplacePlugin } from '@dify/contracts/marketplace'
import type { AgentSoulConfigFormState } from '../agent-composer/form-state'
import type { ToolSettingIssue } from '@/app/components/tools/utils/agent-settings'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import type { AgentProviderTool, AgentTool } from '@/features/agent-v2/agent-composer/form-state'
import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { CollectionType } from '@/app/components/tools/types'
import { checkToolSettings } from '@/app/components/tools/utils/agent-settings'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { useGetLanguage } from '@/context/i18n'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import { consoleQuery } from '@/service/console'
import { marketplacePluginsByInfoQueryOptions } from '@/service/plugin-list-queries'
import { getProviderReference } from '@/utils/provider-reference'

type AgentToolPresentationProvider = Pick<
  AgentProviderTool,
  'kind' | 'id' | 'name' | 'displayName' | 'pluginId' | 'providerType'
>
type AgentToolPresentationSource = AgentTool | AgentToolPresentationProvider

export type AgentToolProviderCatalog = {
  providerById: Map<string, ToolWithProvider>
  failedProviderTypes?: Set<AgentProviderTool['providerType']>
  resolvedProviderTypes: Set<AgentProviderTool['providerType']>
}

export function createAgentToolProviderCatalog({
  buildInTools,
  customTools,
  mcpTools,
  workflowTools,
  buildInToolsError,
  customToolsError,
  mcpToolsError,
  workflowToolsError,
}: {
  buildInTools?: ToolWithProvider[]
  customTools?: ToolWithProvider[]
  mcpTools?: ToolWithProvider[]
  workflowTools?: ToolWithProvider[]
  buildInToolsError?: boolean
  customToolsError?: boolean
  mcpToolsError?: boolean
  workflowToolsError?: boolean
}): AgentToolProviderCatalog {
  const providers = new Map<string, ToolWithProvider>()
  const resolvedProviderTypes = new Set<AgentProviderTool['providerType']>()
  const buildInToolList = Array.isArray(buildInTools) ? buildInTools : []
  const customToolList = Array.isArray(customTools) ? customTools : []
  const workflowToolList = Array.isArray(workflowTools) ? workflowTools : []
  const mcpToolList = Array.isArray(mcpTools) ? mcpTools : []
  const allProviders = [...buildInToolList, ...customToolList, ...workflowToolList, ...mcpToolList]

  if (Array.isArray(buildInTools)) {
    resolvedProviderTypes.add(CollectionType.builtIn)
    resolvedProviderTypes.add('plugin')
  }
  if (Array.isArray(customTools)) resolvedProviderTypes.add(CollectionType.custom)
  if (Array.isArray(workflowTools)) resolvedProviderTypes.add(CollectionType.workflow)
  if (Array.isArray(mcpTools)) resolvedProviderTypes.add(CollectionType.mcp)

  allProviders.forEach((provider) => {
    providers.set(provider.id, provider)
    // Redundant for every type except MCP, which the saved config references by
    // server identifier.
    providers.set(getProviderReference(provider), provider)
    providers.set(provider.name, provider)
    if (provider.plugin_id) {
      providers.set(provider.plugin_id, provider)
      providers.set(`${provider.plugin_id}/${provider.name}`, provider)
    }
  })

  const failedProviderTypes = new Set<AgentProviderTool['providerType']>()
  if (buildInToolsError) {
    failedProviderTypes.add(CollectionType.builtIn)
    failedProviderTypes.add('plugin')
  }
  if (customToolsError) failedProviderTypes.add(CollectionType.custom)
  if (workflowToolsError) failedProviderTypes.add(CollectionType.workflow)
  if (mcpToolsError) failedProviderTypes.add(CollectionType.mcp)
  return {
    failedProviderTypes,
    providerById: providers,
    resolvedProviderTypes,
  }
}

export function useAgentToolProviderCatalog(): AgentToolProviderCatalog {
  const { data: buildInTools, isError: buildInToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools, isError: customToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const { data: workflowTools, isError: workflowToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools, isError: mcpToolsError } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )

  return useMemo(
    () =>
      createAgentToolProviderCatalog({
        buildInTools,
        customTools,
        mcpTools,
        workflowTools,
        buildInToolsError,
        customToolsError,
        mcpToolsError,
        workflowToolsError,
      }),
    [
      buildInTools,
      customTools,
      mcpTools,
      workflowTools,
      buildInToolsError,
      customToolsError,
      mcpToolsError,
      workflowToolsError,
    ],
  )
}

export function getLocalizedText(
  text: Partial<Record<string, string>> | undefined,
  language: string,
) {
  return text?.[language] ?? text?.en_US ?? text?.zh_Hans
}

export function getAgentProviderPluginId(tool: AgentToolPresentationProvider) {
  if (tool.pluginId) return tool.pluginId

  if (tool.providerType !== 'plugin' && tool.providerType !== CollectionType.builtIn) return ''

  const providerIdSegments = tool.id.split('/')
  if (providerIdSegments.length !== 3) return ''

  return providerIdSegments.slice(0, 2).join('/')
}

export function getAgentProviderToolIcon(tool: AgentProviderTool, provider?: ToolWithProvider) {
  if (tool.icon) return tool.icon
  if (provider?.icon) return provider.icon

  const pluginId = getAgentProviderPluginId(tool)
  return pluginId ? getMarketplacePluginIconUrl(pluginId) : undefined
}

function getMarketplacePluginInfo(pluginId: string) {
  const [organization, plugin, ...remainingSegments] = pluginId.split('/')
  if (!organization || !plugin || remainingSegments.length > 0) return undefined

  return {
    organization,
    plugin,
  }
}

function getProviderFallbackDisplayName(tool: AgentToolPresentationProvider) {
  const providerIdSegments = tool.name.split('/').filter(Boolean)
  return providerIdSegments.at(-1) ?? tool.name
}

export function getAgentProviderToolDisplayName({
  language,
  marketplacePlugin,
  provider,
  tool,
}: {
  language: string
  marketplacePlugin?: MarketplacePlugin
  provider?: ToolWithProvider
  tool: AgentToolPresentationProvider
}) {
  if (provider) return tool.displayName ?? getLocalizedText(provider.label, language) ?? tool.name

  return (
    tool.displayName ??
    getLocalizedText(marketplacePlugin?.label ?? marketplacePlugin?.labels, language) ??
    marketplacePlugin?.name ??
    getProviderFallbackDisplayName(tool)
  )
}

export function useAgentToolPresentation(
  tools: AgentToolPresentationSource[],
  { providerById, resolvedProviderTypes }: AgentToolProviderCatalog,
) {
  const language = useGetLanguage()
  const missingMarketplacePluginInfos = useMemo(() => {
    const pluginIds = new Set<string>()

    tools.forEach((tool) => {
      if (
        tool.kind !== 'provider' ||
        !resolvedProviderTypes.has(tool.providerType) ||
        providerById.has(tool.id) ||
        providerById.has(tool.name)
      )
        return

      const pluginId = getAgentProviderPluginId(tool)
      if (pluginId) pluginIds.add(pluginId)
    })

    return Array.from(pluginIds).flatMap((pluginId) => {
      const info = getMarketplacePluginInfo(pluginId)
      return info ? [info] : []
    })
  }, [providerById, resolvedProviderTypes, tools])
  const { data: missingMarketplacePluginsData } = useQuery(
    marketplacePluginsByInfoQueryOptions(missingMarketplacePluginInfos),
  )
  const marketplacePluginById = useMemo(
    () =>
      new Map(
        (missingMarketplacePluginsData?.data.list ?? []).map(({ plugin }) => [
          plugin.plugin_id,
          plugin,
        ]),
      ),
    [missingMarketplacePluginsData],
  )
  const toolDisplayNameById = useMemo(() => {
    const displayNames = new Map<string, string>()

    tools.forEach((tool) => {
      if (tool.kind !== 'provider') return

      const provider = providerById.get(tool.id) ?? providerById.get(tool.name)
      const marketplacePlugin = marketplacePluginById.get(getAgentProviderPluginId(tool))
      displayNames.set(
        tool.id,
        getAgentProviderToolDisplayName({ language, marketplacePlugin, provider, tool }),
      )
    })

    return displayNames
  }, [language, marketplacePluginById, providerById, tools])

  return {
    language,
    marketplacePluginById,
    toolDisplayNameById,
  }
}

export function getProviderCredentialType(
  provider?: ToolWithProvider,
): AgentProviderTool['credentialType'] {
  if (!provider) return undefined

  if (Object.keys(provider.team_credentials ?? {}).length > 0) return 'api-key'

  if (provider.type === CollectionType.builtIn && provider.allow_delete) return 'oauth2'

  return undefined
}

export function getProviderCredentialVariant(
  tool: AgentProviderTool,
  provider: ToolWithProvider,
  providerCredentialType: AgentProviderTool['credentialType'],
) {
  if (!providerCredentialType) return 'none' as const

  // Team-scoped credentials have no credential reference in the saved agent config,
  // so the current provider authorization must override a reflected unauthorized state.
  if (tool.credentialId || provider.is_team_authorization) return 'authorized' as const

  if (tool.credentialVariant !== 'none') return tool.credentialVariant

  return 'unauthorized' as const
}

export type AgentToolPublishIssue = {
  tool: AgentProviderTool
  actionId?: string
  actionName?: string
} & (
  | ToolSettingIssue
  | { type: 'uninstalled'; warning?: false }
  | { type: 'unauthorized'; warning?: false }
)

type ToolDraft = Pick<AgentSoulConfigFormState, 'toolSettings' | 'knowledgeRetrievals'>

export function getAgentToolPublishIssues(
  tools: AgentTool[],
  { providerById, resolvedProviderTypes, failedProviderTypes }: AgentToolProviderCatalog,
  draft?: ToolDraft,
): AgentToolPublishIssue[] {
  const issues: AgentToolPublishIssue[] = []
  const exposed = new Set<string>()
  for (const tool of tools) {
    if (tool.kind !== 'provider') continue
    const actions = tool.actions.filter((action) => action.enabled !== false)
    if (tool.actions.length && !actions.length) continue
    const provider = providerById.get(tool.id) ?? providerById.get(tool.name)
    if (failedProviderTypes?.has(tool.providerType)) {
      issues.push({ type: 'retry', tool })
      continue
    }
    if (!provider) {
      issues.push({
        type: resolvedProviderTypes.has(tool.providerType) ? 'uninstalled' : 'loading',
        tool,
      })
      continue
    }
    if (
      getProviderCredentialVariant(tool, provider, getProviderCredentialType(provider)) ===
      'unauthorized'
    ) {
      issues.push({ type: 'unauthorized', tool })
      continue
    }

    const declarations = provider.tools ?? []
    for (const action of actions) {
      const matches = action.providerWide
        ? declarations.filter(
            (item) => !actions.some((other) => !other.providerWide && other.toolName === item.name),
          )
        : declarations.filter((item) => item.name === action.toolName)
      const target = { tool, actionId: action.id, actionName: action.toolName }
      if (!matches.length && (!action.providerWide || !declarations.length))
        issues.push({ ...target, type: 'unavailable' })
      for (const declaration of matches) {
        const name = declaration.name
        const operation = { ...target, actionName: name }
        const research =
          tool.providerType === CollectionType.builtIn &&
          tool.id === 'knowledge_fs' &&
          name === 'create_research_task'
        const spaces = research
          ? (draft?.knowledgeRetrievals.filter((item) => item.controlSpaceId && !item.isMissing)
              .length ?? 0)
          : 0
        const names =
          spaces > 1 ? Array.from({ length: spaces }, (_, i) => `${name}_${i + 1}`) : [name]
        if (names.some((alias) => exposed.has(alias)))
          issues.push({ ...operation, type: 'duplicate' })
        for (const alias of names) exposed.add(alias)
        if (research && !spaces) issues.push({ ...operation, type: 'knowledge' })
        const settings = action.providerWide ? {} : (draft?.toolSettings[action.id] ?? {})
        const findings = checkToolSettings(declaration.parameters ?? [], settings, {
          research,
          audio: tool.id === 'audio' && (name === 'asr' || name === 'tts'),
          allowFirstOption: true,
        })
        for (const finding of findings) issues.push({ ...operation, ...finding })
      }
    }
  }
  return issues
}

export function getAgentToolPublishIssue(
  tools: AgentTool[],
  catalog: AgentToolProviderCatalog,
  draft?: ToolDraft,
) {
  return getAgentToolPublishIssues(tools, catalog, draft).find((issue) => !issue.warning)
}
