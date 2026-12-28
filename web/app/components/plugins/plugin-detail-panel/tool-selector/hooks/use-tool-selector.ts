import type { ReasoningConfigValue } from '../components/reasoning-config-form'
import type { ToolParameter } from '@/app/components/tools/types'
import type { ToolDefaultValue, ToolValue } from '@/app/components/workflow/block-selector/types'
import type { ResourceVarInputs } from '@/app/components/workflow/nodes/_base/types'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { CollectionType } from '@/app/components/tools/types'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { applyToolConfigChange } from '@/app/components/tools/utils/reset-on-change'
import {
  generateFormValue,
  getPlainValue,
  getStructureValue,
  resetToolSettingFieldValue,
  toolParametersToFormSchemas,
} from '@/app/components/tools/utils/to-form-schema'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import { consoleQuery } from '@/service/console'
import { invalidateInstalledPluginList } from '@/service/plugin-refresh'
import { matchesProviderReference } from '@/utils/provider-reference'
import { resetReasoningConfigEntry } from '../components/reasoning-config-form.helpers'
import { usePluginInstalledCheck } from './use-plugin-installed-check'

export type TabType = 'settings' | 'params'

type UseToolSelectorProps = {
  value?: ToolValue
  onSelect: (tool: ToolValue) => void
  onSelectMultiple?: (tool: ToolValue[]) => void
}

export function useToolSelector({ value, onSelect, onSelectMultiple }: UseToolSelectorProps) {
  const [isShow, setIsShow] = useState(false)
  const [isShowChooseTool, setIsShowChooseTool] = useState(false)
  const [currType, setCurrType] = useState<TabType>('settings')

  const buildInToolsQuery = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const customToolsQuery = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const workflowToolsQuery = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const mcpToolsQuery = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const { data: buildInTools } = buildInToolsQuery
  const { data: customTools } = customToolsQuery
  const { data: workflowTools } = workflowToolsQuery
  const { data: mcpTools } = mcpToolsQuery
  const queryClient = useQueryClient()
  const selectedPluginId = value?.plugin_id
  const selectedProviderName = value?.provider_name
  const selectedProviderType = value?.type

  const currentProvider = useMemo(() => {
    const mergedTools = [
      ...(buildInTools || []),
      ...(customTools || []),
      ...(workflowTools || []),
      ...(mcpTools || []),
    ]
    // Historical shape: ``provider_name`` stores the provider reference, not a name.
    return mergedTools.find((toolWithProvider) =>
      matchesProviderReference(toolWithProvider, value?.provider_name),
    )
  }, [value, buildInTools, customTools, workflowTools, mcpTools])
  const areToolProvidersSettled = [
    buildInToolsQuery,
    customToolsQuery,
    workflowToolsQuery,
    mcpToolsQuery,
  ].every((toolProvidersQuery) => toolProvidersQuery.isFetched)

  const currentTool = useMemo(() => {
    return currentProvider?.tools.find((tool) => tool.name === value?.tool_name)
  }, [currentProvider?.tools, value?.tool_name])
  const providerPluginId = useMemo(() => {
    if (currentProvider) return currentProvider.plugin_id ?? selectedPluginId ?? null

    if (selectedPluginId) return selectedPluginId

    if (!areToolProvidersSettled || !selectedProviderName) return undefined

    // Legacy tool values may only carry the built-in provider id, which remains
    // enough to recover the underlying plugin id for marketplace-backed tools.
    if (selectedProviderType && selectedProviderType !== CollectionType.builtIn) return null

    const providerNameSegments = selectedProviderName.split('/')
    if (providerNameSegments.length !== 3) return null

    return providerNameSegments.slice(0, 2).join('/')
  }, [
    areToolProvidersSettled,
    currentProvider,
    selectedPluginId,
    selectedProviderName,
    selectedProviderType,
  ])

  const { inMarketPlace, manifest, pluginID } = usePluginInstalledCheck({
    providerPluginId,
    enabled:
      !!value?.provider_name &&
      (!currentProvider || !currentTool) &&
      (currentProvider !== undefined || areToolProvidersSettled || !!value?.plugin_id),
  })

  const currentToolSettings = useMemo(() => {
    if (!currentProvider) return []
    return (
      currentProvider.tools
        .find((tool) => tool.name === value?.tool_name)
        ?.parameters.filter((param) => param.form !== 'llm') || []
    )
  }, [currentProvider, value])

  const currentToolParams = useMemo(() => {
    if (!currentProvider) return []
    return (
      currentProvider.tools
        .find((tool) => tool.name === value?.tool_name)
        ?.parameters.filter((param) => param.form === 'llm') || []
    )
  }, [currentProvider, value])

  const settingsFormSchemas = toolParametersToFormSchemas(currentToolSettings)
  const paramsFormSchemas = toolParametersToFormSchemas(currentToolParams)

  const showTabSlider = currentToolSettings.length > 0 && currentToolParams.length > 0
  const userSettingsOnly = currentToolSettings.length > 0 && !currentToolParams.length
  const reasoningConfigOnly = currentToolParams.length > 0 && !currentToolSettings.length

  const manifestIcon = useMemo(() => {
    if (!manifest || !pluginID) return ''
    return getMarketplacePluginIconUrl(pluginID)
  }, [manifest, pluginID])

  const getToolValue = (tool: ToolDefaultValue): ToolValue => {
    const settingValues = generateFormValue(
      tool.params,
      toolParametersToFormSchemas(
        (tool.paramSchemas as ToolParameter[]).filter((param) => param.form !== 'llm'),
      ),
    )
    const paramValues = generateFormValue(
      tool.params,
      toolParametersToFormSchemas(
        (tool.paramSchemas as ToolParameter[]).filter((param) => param.form === 'llm'),
      ),
      true,
    )
    return {
      provider_name: tool.provider_id,
      provider_show_name: tool.provider_name,
      plugin_id: tool.plugin_id,
      tool_name: tool.tool_name,
      tool_label: tool.tool_label,
      tool_description: tool.tool_description,
      settings: settingValues,
      parameters: paramValues,
      enabled: tool.is_team_authorization,
      extra: {
        description: tool.tool_description,
      },
      type: tool.provider_type,
    }
  }

  const handleSelectTool = (tool: ToolDefaultValue) => {
    const toolValue = getToolValue(tool)
    onSelect(toolValue)
  }

  const handleSelectMultipleTool = (tools: ToolDefaultValue[]) => {
    const toolValues = tools.map((item) => getToolValue(item))
    onSelectMultiple?.(toolValues)
  }

  const handleDescriptionChange = (description: string) => {
    if (!value) return
    onSelect({
      ...value,
      extra: {
        ...value.extra,
        description: description || '',
      },
    })
  }

  const settingsValue = getPlainValue((value?.settings || {}) as Record<string, { value: unknown }>)
  const handleFormChange = (change: {
    settings?: ResourceVarInputs
    parameters?: ReasoningConfigValue
  }) => {
    if (!value) return
    const parameters = (value.parameters ?? {}) as ReasoningConfigValue
    const next = applyToolConfigChange<unknown>(
      [...settingsFormSchemas, ...paramsFormSchemas],
      { settings: settingsValue, parameters },
      change,
      (schema) =>
        schema.form === 'llm'
          ? resetReasoningConfigEntry(schema, parameters[schema.variable])
          : resetToolSettingFieldValue(schema),
    )
    onSelect({
      ...value,
      ...(next.settings !== settingsValue && { settings: getStructureValue(next.settings) }),
      ...(next.parameters !== parameters && { parameters: next.parameters }),
    })
  }

  const handleSettingsFormChange = (settings: ResourceVarInputs) => handleFormChange({ settings })
  const handleParamsFormChange = (parameters: ReasoningConfigValue) =>
    handleFormChange({ parameters })

  const handleEnabledChange = (state: boolean) => {
    if (!value) return
    onSelect({
      ...value,
      enabled: state,
    })
  }

  const handleAuthorizationItemClick = (id: string) => {
    if (!value) return
    onSelect({
      ...value,
      credential_id: id,
    })
  }

  const handleInstall = async () => {
    try {
      await invalidateInstalledPluginList(queryClient, PluginCategoryEnum.tool)
    } catch (error) {
      console.error('Failed to invalidate installed plugin list cache', error)
    }
  }

  return {
    isShow,
    setIsShow,
    isShowChooseTool,
    setIsShowChooseTool,
    currType,
    setCurrType,

    currentProvider,
    currentTool,
    currentToolSettings,
    currentToolParams,
    settingsFormSchemas,
    paramsFormSchemas,
    showTabSlider,
    userSettingsOnly,
    reasoningConfigOnly,
    manifestIcon,
    inMarketPlace,
    manifest,
    settingsValue,

    handleSelectTool,
    handleSelectMultipleTool,
    handleDescriptionChange,
    handleSettingsFormChange,
    handleParamsFormChange,
    handleEnabledChange,
    handleAuthorizationItemClick,
    handleInstall,
  }
}
