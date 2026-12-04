'use client'

import type { TFunction } from 'i18next'
import type { ReactNode } from 'react'
import type { AgentOrchestrateAddAction, AgentOrchestrateAddedItem } from '../add-actions-context'
import type { Tool } from '@/app/components/tools/types'
import type { ToolValue } from '@/app/components/workflow/block-selector/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import type {
  AgentFileNode,
  AgentKnowledgeRetrievalItem,
  AgentSkill,
  AgentTool,
} from '@/features/agent-v2/agent-composer/form-state'
import type { AgentProviderToolDefaultValue } from '@/features/agent-v2/agent-composer/store-modules/tools'
import { cn } from '@langgenius/dify-ui/cn'
import { FileTreeIcon } from '@langgenius/dify-ui/file-tree'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { parseToolProviderType } from '@/app/components/tools/provider-type'
import { CollectionType } from '@/app/components/tools/types'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import BlockIcon from '@/app/components/workflow/block-icon'
import { ToolType } from '@/app/components/workflow/block-selector/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { useGetLanguage } from '@/context/i18n'
import { ENABLE_AGENT_CLI_TOOLS } from '@/features/agent-v2/agent-editor/feature-flags'
import { useMarketplace } from '@/features/marketplace/client'
import { consoleQuery } from '@/service/console'
import { getProviderReference, matchesProviderReference } from '@/utils/provider-reference'
import { useAgentPromptToolIconResolver } from './hooks'

export type SlashMenuView = 'main' | 'skills' | 'files' | 'tools' | 'knowledge'

export type SlashMenuCategory = {
  key: Exclude<SlashMenuView, 'main'>
  label: string
  icon: string
}

type AgentPromptSlashMenuProps = {
  view: SlashMenuView
  categories: SlashMenuCategory[]
  skills: AgentSkill[]
  files: AgentFileNode[]
  configuredTools: AgentTool[]
  onAddProviderTools: (tools: AgentProviderToolDefaultValue[]) => void
  onAddCliTool?: AgentOrchestrateAddAction
  onAddFile?: AgentOrchestrateAddAction
  onAddKnowledge?: AgentOrchestrateAddAction
  onAddSkill?: AgentOrchestrateAddAction
  canAddWorkspaceSkill?: boolean
  knowledgeRetrievals: AgentKnowledgeRetrievalItem[]
  onBack: () => void
  onOpenCategory: (view: Exclude<SlashMenuView, 'main'>) => void
  onInsertToken: (token: string) => void
}

const agentPromptSlashMenuItemProps = {
  'data-agent-prompt-menu-item': '',
} as const

const createReferenceToken = (kind: string, id: string, label?: string) =>
  `[§${kind}:${id}${label ? `:${label}` : ''}§]`

const createConfigReferenceToken = (kind: 'skill' | 'file', name: string, label: string) =>
  createReferenceToken(kind, name, label)

const isPromptReferenceItem = (
  item: AgentOrchestrateAddedItem,
): item is AgentFileNode | AgentSkill => 'id' in item && 'name' in item

const isAgentFileNode = (item: AgentOrchestrateAddedItem): item is AgentFileNode => 'icon' in item

const isCliToolItem = (
  item: AgentOrchestrateAddedItem,
): item is Extract<AgentTool, { kind: 'cli' }> => 'kind' in item && item.kind === 'cli'

const isKnowledgeRetrievalItem = (
  item: AgentOrchestrateAddedItem,
): item is AgentKnowledgeRetrievalItem =>
  'controlSpaceId' in item ||
  'queryMode' in item ||
  'customQuery' in item ||
  'selectedDatasets' in item ||
  'nameKey' in item

export function AgentPromptSlashMenu({
  view,
  categories,
  skills,
  files,
  configuredTools,
  onAddProviderTools,
  onAddCliTool,
  onAddFile,
  onAddKnowledge,
  onAddSkill,
  canAddWorkspaceSkill = true,
  knowledgeRetrievals,
  onBack,
  onOpenCategory,
  onInsertToken,
}: AgentPromptSlashMenuProps) {
  const { t } = useTranslation(['agentV2'])
  const title = categories.find((category) => category.key === view)?.label
  const insertTokens = (tokens: string[]) => {
    if (tokens.length > 0) onInsertToken(tokens.join(' '))
  }
  const handleAddFromFooter = (skillSource?: 'library' | 'upload') => {
    if (view === 'skills') {
      onAddSkill?.({
        skillSource,
        onAdded: (items) => {
          insertTokens(
            items
              .filter(isPromptReferenceItem)
              .map((item) => createConfigReferenceToken('skill', item.id, item.name)),
          )
        },
      })
      return
    }

    if (view === 'files') {
      onAddFile?.({
        onAdded: (items) => {
          insertTokens(
            items
              .filter(isAgentFileNode)
              .map((item) =>
                createConfigReferenceToken('file', item.configName ?? item.id, item.name),
              ),
          )
        },
      })
      return
    }

    if (view === 'knowledge') {
      onAddKnowledge?.({
        onAdded: (items) => {
          insertTokens(
            items
              .filter(isKnowledgeRetrievalItem)
              .map((item) =>
                createReferenceToken('knowledge', item.id, getKnowledgeRetrievalName(item, t)),
              ),
          )
        },
      })
    }
  }

  if (view === 'main') {
    return (
      <AgentPromptSlashPanel className="w-50">
        <div className="flex flex-col gap-px p-1">
          {categories.map((category) => (
            <button
              key={category.key}
              type="button"
              {...agentPromptSlashMenuItemProps}
              data-agent-prompt-menu-category={category.key}
              className="flex h-6 w-full items-center gap-1 rounded-md ps-3 pe-2 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
              onClick={() => onOpenCategory(category.key)}
            >
              <span
                aria-hidden
                className={`${category.icon} size-4 shrink-0 text-text-secondary`}
              />
              <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
                {category.label}
              </span>
              <span
                aria-hidden
                className="i-ri-arrow-right-s-line size-3.5 shrink-0 text-text-tertiary"
              />
            </button>
          ))}
        </div>
      </AgentPromptSlashPanel>
    )
  }

  return (
    <AgentPromptSlashPanel className="w-90">
      <div className="flex flex-col p-1">
        <button
          type="button"
          {...agentPromptSlashMenuItemProps}
          data-agent-prompt-menu-back=""
          className="flex h-6 w-full items-center gap-1 rounded-md ps-3 pe-2 text-start text-text-tertiary hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
          onClick={onBack}
        >
          <span aria-hidden className="i-ri-arrow-left-line size-4 shrink-0" />
          <span className="min-w-0 flex-1 truncate system-xs-medium-uppercase">{title}</span>
        </button>
        {view === 'skills' && (
          <AgentPromptSkillRows skills={skills} onInsertToken={onInsertToken} />
        )}
        {view === 'files' && <AgentPromptFileRows files={files} onInsertToken={onInsertToken} />}
        {view === 'tools' && (
          <AgentPromptToolRows
            configuredTools={configuredTools}
            onAddProviderTools={onAddProviderTools}
            onInsertToken={onInsertToken}
          />
        )}
        {view === 'knowledge' && (
          <AgentPromptKnowledgeRows
            knowledgeRetrievals={knowledgeRetrievals}
            onInsertToken={onInsertToken}
          />
        )}
      </div>
      {view === 'tools' ? (
        <AgentPromptToolFooter
          onAddCliTool={
            ENABLE_AGENT_CLI_TOOLS
              ? () => {
                  onAddCliTool?.({
                    onAdded: (items) => {
                      insertTokens(
                        items
                          .filter(isCliToolItem)
                          .map((item) => createReferenceToken('cli_tool', item.id, item.name)),
                      )
                    },
                  })
                }
              : undefined
          }
        />
      ) : view === 'skills' ? (
        <div className="flex flex-col border-t border-divider-subtle p-1">
          {canAddWorkspaceSkill && (
            <AgentPromptSkillAddButton
              icon="i-custom-vender-agent-v2-building-blocks"
              label={t(($) => $['agentDetail.configure.skills.addMenu.workspace.label'])}
              onClick={() => handleAddFromFooter('library')}
            />
          )}
          <AgentPromptSkillAddButton
            icon="i-ri-upload-cloud-2-line"
            label={t(($) => $['agentDetail.configure.skills.addMenu.upload.label'])}
            onClick={() => handleAddFromFooter('upload')}
          />
        </div>
      ) : (
        (view !== 'knowledge' || onAddKnowledge !== undefined) && (
          <div className="border-t border-divider-subtle p-1">
            <button
              type="button"
              {...agentPromptSlashMenuItemProps}
              className="flex h-6 w-full items-center gap-1 rounded-md ps-3 pe-2 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
              onClick={() => handleAddFromFooter()}
            >
              <span aria-hidden className="i-ri-add-line size-4 shrink-0 text-text-secondary" />
              <span className="system-sm-regular text-text-secondary">
                {view === 'files' && t(($) => $['agentDetail.configure.files.add'])}
                {view === 'knowledge' &&
                  t(($) => $['agentDetail.configure.knowledgeRetrieval.add'])}
              </span>
            </button>
          </div>
        )
      )}
    </AgentPromptSlashPanel>
  )
}

function AgentPromptSkillAddButton({
  icon,
  label,
  onClick,
}: {
  icon: string
  label: string
  onClick: () => void
}) {
  return (
    <button
      type="button"
      {...agentPromptSlashMenuItemProps}
      className="flex h-6 w-full items-center gap-1 rounded-md ps-3 pe-2 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
      onClick={onClick}
    >
      <span aria-hidden className={`${icon} size-4 shrink-0 text-text-secondary`} />
      <span className="system-sm-regular text-text-secondary">{label}</span>
    </button>
  )
}

function AgentPromptSlashPanel({
  className,
  children,
}: {
  className: string
  children: ReactNode
}) {
  return (
    <div
      className={`${className} isolate overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-[5px]`}
    >
      {children}
    </div>
  )
}

function AgentPromptSkillRows({
  skills,
  onInsertToken,
}: {
  skills: AgentSkill[]
  onInsertToken: (token: string) => void
}) {
  return (
    <>
      {skills.map((skill) => (
        <AgentPromptSubmenuRow
          key={skill.id}
          icon="i-ri-box-3-line"
          label={skill.name}
          onClick={() => onInsertToken(createConfigReferenceToken('skill', skill.id, skill.name))}
        />
      ))}
    </>
  )
}

function AgentPromptFileRows({
  files,
  depth = 0,
  onInsertToken,
}: {
  files: AgentFileNode[]
  depth?: number
  onInsertToken: (token: string) => void
}) {
  return (
    <>
      {files.map((file) => (
        <div key={file.id}>
          <AgentPromptSubmenuRow
            icon={<FileTreeIcon type={file.children?.length ? 'folder' : file.icon} />}
            label={file.name}
            depth={depth}
            hasChildren={!!file.children?.length}
            onClick={() => {
              if (!file.children?.length)
                onInsertToken(
                  createConfigReferenceToken('file', file.configName ?? file.id, file.name),
                )
            }}
          />
          {!!file.children?.length && (
            <AgentPromptFileRows
              files={file.children}
              depth={depth + 1}
              onInsertToken={onInsertToken}
            />
          )}
        </div>
      ))}
    </>
  )
}

function AgentPromptToolRows({
  configuredTools,
  onAddProviderTools,
  onInsertToken,
}: {
  configuredTools: AgentTool[]
  onAddProviderTools: (tools: AgentProviderToolDefaultValue[]) => void
  onInsertToken: (token: string) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const language = useGetLanguage()
  const { getProviderIcons } = useAgentPromptToolIconResolver()
  const [activeTab, setActiveTab] = useState<ToolPromptTab>('all')
  const [expandedProviderIds, setExpandedProviderIds] = useState<Set<string>>(() => new Set())
  const { data: builtInTools = [] } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools = [] } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const { data: workflowTools = [] } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools = [] } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const configuredCliTools = ENABLE_AGENT_CLI_TOOLS
    ? configuredTools.filter((tool) => tool.kind === 'cli')
    : []
  const selectedTools = useMemo(
    () => configuredTools.flatMap(toSelectedToolValue),
    [configuredTools],
  )
  const availableProviders = useMemo(() => {
    let providers: ToolWithProvider[] = []
    if (activeTab === 'all')
      providers = [...builtInTools, ...workflowTools, ...customTools, ...mcpTools]
    if (activeTab === ToolType.BuiltIn) providers = builtInTools
    if (activeTab === ToolType.Workflow) providers = workflowTools
    if (activeTab === ToolType.Custom) providers = customTools
    if (activeTab === ToolType.MCP) providers = mcpTools

    return prioritizeItems(providers, (provider) =>
      provider.tools.some((tool) => isToolSelected(selectedTools, provider, tool)),
    )
  }, [activeTab, builtInTools, customTools, mcpTools, selectedTools, workflowTools])
  const tabs = [
    { key: 'all' as const, label: t(($) => $['agentDetail.configure.tools.toolTabs.all']) },
    {
      key: ToolType.BuiltIn,
      label: t(($) => $['agentDetail.configure.tools.toolTabs.plugins']),
    },
    {
      key: ToolType.Workflow,
      label: t(($) => $['agentDetail.configure.tools.toolTabs.workflow']),
    },
    { key: ToolType.Custom, label: t(($) => $['agentDetail.configure.tools.toolTabs.custom']) },
    { key: ToolType.MCP, label: t(($) => $['agentDetail.configure.tools.toolTabs.mcp']) },
    ...(ENABLE_AGENT_CLI_TOOLS
      ? [{ key: 'cli' as const, label: t(($) => $['agentDetail.configure.tools.toolTabs.cli']) }]
      : []),
  ]

  const selectTools = (tools: AgentProviderToolDefaultValue[]) => {
    onAddProviderTools(tools)
  }

  const toggleProvider = (providerId: string) => {
    setExpandedProviderIds((currentIds) => {
      const nextIds = new Set(currentIds)
      if (nextIds.has(providerId)) nextIds.delete(providerId)
      else nextIds.add(providerId)

      return nextIds
    })
  }

  const handleSelectProvider = (provider: ToolWithProvider) => {
    const { icon, iconDark } = getProviderIcons(provider)
    selectTools(
      provider.tools.map((tool) => toToolDefaultValue(provider, tool, language, icon, iconDark)),
    )
    onInsertToken(
      createReferenceToken(
        'tool',
        `${getProviderReference(provider)}/*`,
        getProviderLabel(provider, language),
      ),
    )
  }

  const handleSelectTool = (provider: ToolWithProvider, tool: Tool) => {
    const { icon, iconDark } = getProviderIcons(provider)
    const selectedTool = toToolDefaultValue(provider, tool, language, icon, iconDark)
    selectTools([selectedTool])
    onInsertToken(
      createReferenceToken(
        'tool',
        `${getProviderReference(provider)}/${tool.name}`,
        selectedTool.tool_label,
      ),
    )
  }

  return (
    <div>
      <div className="flex gap-1 px-2 py-1">
        {tabs.map((tab) => (
          <button
            key={tab.key}
            type="button"
            {...agentPromptSlashMenuItemProps}
            className={cn(
              'flex h-6 shrink-0 items-center rounded-md px-2 system-xs-medium text-text-tertiary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
              activeTab === tab.key && 'bg-state-base-active system-xs-semibold text-text-primary',
            )}
            onClick={() => setActiveTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div className="max-h-116 overflow-y-auto px-1 pb-1">
        {activeTab === 'cli'
          ? configuredCliTools.map((tool) => (
              <AgentPromptCliToolRow
                key={tool.id}
                tool={tool}
                onClick={() => onInsertToken(createReferenceToken('cli_tool', tool.id, tool.name))}
              />
            ))
          : availableProviders
              .filter((provider) => provider.tools.length > 0)
              .map((provider) => (
                <div key={provider.id}>
                  <AgentPromptProviderToolRow
                    provider={provider}
                    typeLabel={getProviderTypeLabel(provider, t)}
                    selectedTools={selectedTools}
                    language={language}
                    isExpanded={expandedProviderIds.has(provider.id)}
                    getProviderIcons={getProviderIcons}
                    onClick={() => handleSelectProvider(provider)}
                    onToggle={() => toggleProvider(provider.id)}
                  />
                  {expandedProviderIds.has(provider.id) &&
                    prioritizeItems(provider.tools, (tool) =>
                      isToolSelected(selectedTools, provider, tool),
                    ).map((tool) => (
                      <AgentPromptProviderToolActionRow
                        key={tool.name}
                        tool={tool}
                        language={language}
                        onClick={() => handleSelectTool(provider, tool)}
                      />
                    ))}
                </div>
              ))}
      </div>
    </div>
  )
}

type ToolPromptTab = ToolType | 'cli'

function prioritizeItems<T>(items: T[], isPriority: (item: T) => boolean) {
  const priorityItems: T[] = []
  const remainingItems: T[] = []

  items.forEach((item) => {
    if (isPriority(item)) priorityItems.push(item)
    else remainingItems.push(item)
  })

  return [...priorityItems, ...remainingItems]
}

function getLocalizedText(text: Record<string, string> | undefined | null, language: string) {
  if (!text) return ''

  return (
    text[language] ??
    text['en-US'] ??
    text.en_US ??
    text.zh_Hans ??
    Object.values(text).find(Boolean) ??
    ''
  )
}

function toSelectedToolValue(tool: AgentTool): ToolValue[] {
  if (tool.kind !== 'provider') return []

  return tool.actions.map((action) => ({
    provider_name: tool.id,
    tool_name: action.toolName,
    tool_label: action.name,
    tool_description: action.description,
  }))
}

function toToolDefaultValue(
  provider: ToolWithProvider,
  tool: Tool,
  language: string,
  providerIcon: ToolWithProvider['icon'] | undefined,
  providerIconDark: ToolWithProvider['icon'] | undefined,
): AgentProviderToolDefaultValue {
  const params: Record<string, string> = {}
  tool.parameters?.forEach((parameter) => {
    params[parameter.name] = ''
  })

  const label = getLocalizedText(tool.label, language) || tool.name
  const description = getLocalizedText(tool.description, language)
  const providerLabel = getLocalizedText(provider.label, language) || provider.name

  return {
    provider_id: getProviderReference(provider),
    provider_type: parseToolProviderType(provider.type),
    provider_name: provider.name,
    provider_show_name: providerLabel,
    plugin_id: provider.plugin_id,
    plugin_unique_identifier: provider.plugin_unique_identifier,
    provider_icon: providerIcon,
    provider_icon_dark: providerIconDark,
    tool_name: tool.name,
    tool_label: label,
    tool_description: description,
    title: label,
    allowDelete: provider.allow_delete,
    is_team_authorization: provider.is_team_authorization,
    paramSchemas: tool.parameters,
    params,
    output_schema: tool.output_schema,
    meta: provider.meta,
  }
}

function isToolSelected(selectedTools: ToolValue[], provider: ToolWithProvider, tool: Tool) {
  return selectedTools.some(
    (selectedTool) =>
      (selectedTool.provider_name === provider.name ||
        matchesProviderReference(provider, selectedTool.provider_name)) &&
      selectedTool.tool_name === tool.name,
  )
}

function getProviderLabel(provider: ToolWithProvider, language: string) {
  return getLocalizedText(provider.label, language) || provider.name
}

function getProviderTypeLabel(provider: ToolWithProvider, t: TFunction<['agentV2']>) {
  if (provider.type === CollectionType.workflow)
    return t(($) => $['agentDetail.configure.tools.toolTabs.workflow'])
  if (provider.type === CollectionType.custom)
    return t(($) => $['agentDetail.configure.tools.toolTabs.custom'])
  if (provider.type === CollectionType.mcp)
    return t(($) => $['agentDetail.configure.tools.toolTabs.mcp'])

  return t(($) => $['agentDetail.configure.tools.toolTabs.plugins'])
}

function AgentPromptProviderToolRow({
  provider,
  typeLabel,
  selectedTools,
  language,
  isExpanded,
  getProviderIcons,
  onClick,
  onToggle,
}: {
  provider: ToolWithProvider
  typeLabel: string
  selectedTools: ToolValue[]
  language: string
  isExpanded: boolean
  getProviderIcons: ReturnType<typeof useAgentPromptToolIconResolver>['getProviderIcons']
  onClick: () => void
  onToggle: () => void
}) {
  const selectedToolsCount = provider.tools.filter((tool) =>
    isToolSelected(selectedTools, provider, tool),
  ).length
  const providerLabel = getProviderLabel(provider, language)

  return (
    <div className="group flex h-7 w-full items-center gap-px overflow-hidden rounded-md">
      <button
        type="button"
        {...agentPromptSlashMenuItemProps}
        className="flex min-w-0 flex-1 items-center gap-1.5 rounded-s-md py-1 ps-2 pe-1 text-start group-hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
        onClick={onClick}
      >
        <AgentPromptProviderIcon provider={provider} getProviderIcons={getProviderIcons} />
        <span className="flex min-w-0 flex-1 items-center">
          <span className="min-w-0 truncate system-sm-regular text-text-secondary">
            {providerLabel}
          </span>
          {selectedToolsCount > 0 && selectedToolsCount < provider.tools.length && (
            <span className="ms-1.5 shrink-0 rounded-[5px] border border-divider-deep bg-components-badge-bg-dimm px-1 py-0.5 system-2xs-medium-uppercase text-text-tertiary">
              {selectedToolsCount}
            </span>
          )}
        </span>
        <span className="shrink-0 system-xs-regular text-text-quaternary">{typeLabel}</span>
      </button>
      <button
        type="button"
        {...agentPromptSlashMenuItemProps}
        aria-label={providerLabel}
        aria-expanded={isExpanded}
        className="flex size-7 shrink-0 items-center justify-center rounded-e-md text-text-tertiary group-hover:bg-state-base-hover hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
        onClick={onToggle}
      >
        <span
          aria-hidden
          className={`${isExpanded ? 'i-ri-arrow-down-s-line' : 'i-ri-arrow-right-s-line'} size-4`}
        />
      </button>
    </div>
  )
}

function AgentPromptProviderIcon({
  provider,
  getProviderIcons,
}: {
  provider: ToolWithProvider
  getProviderIcons: ReturnType<typeof useAgentPromptToolIconResolver>['getProviderIcons']
}) {
  const { icon, iconDark } = getProviderIcons(provider)

  return (
    <BlockIcon
      className="shrink-0"
      type={BlockEnum.Tool}
      size="sm"
      toolIcon={icon}
      toolIconDark={iconDark}
      toolProviderType={provider.type}
    />
  )
}

function AgentPromptToolFooter({ onAddCliTool }: { onAddCliTool?: () => void }) {
  const { t } = useTranslation(['agentV2', 'plugin'])
  const marketplace = useMarketplace()

  if (!marketplace && !onAddCliTool) return null

  return (
    <div className="border-t border-divider-subtle p-1">
      {marketplace && (
        <a
          href={marketplace.category(PluginCategoryEnum.tool)}
          target="_blank"
          rel="noreferrer"
          {...agentPromptSlashMenuItemProps}
          className="flex h-7 w-full items-center gap-1.5 rounded-md px-2 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
        >
          <span aria-hidden className="i-ri-store-2-line size-4 shrink-0 text-text-secondary" />
          <span className="system-sm-regular text-text-secondary">
            {t(($) => $.findMoreInMarketplace, { ns: 'plugin' })}
          </span>
        </a>
      )}
      {onAddCliTool && (
        <button
          type="button"
          {...agentPromptSlashMenuItemProps}
          className="flex h-7 w-full items-center gap-1.5 rounded-md px-2 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
          onClick={onAddCliTool}
        >
          <span aria-hidden className="i-ri-add-line size-4 shrink-0 text-text-secondary" />
          <span className="system-sm-regular text-text-secondary">
            {t(($) => $['agentDetail.configure.tools.cliDialog.title'], { ns: 'agentV2' })}
          </span>
        </button>
      )}
    </div>
  )
}

function AgentPromptProviderToolActionRow({
  tool,
  language,
  onClick,
}: {
  tool: Tool
  language: string
  onClick: () => void
}) {
  return (
    <button
      type="button"
      {...agentPromptSlashMenuItemProps}
      className="flex h-6 w-full items-center gap-1 rounded-md text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
      onClick={onClick}
    >
      <span className="ms-4 h-full w-px shrink-0 bg-divider-subtle" />
      <span className="flex min-w-0 flex-1 items-center gap-1 py-1 ps-3 pe-2">
        <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
          {getLocalizedText(tool.label, language) || tool.name}
        </span>
      </span>
    </button>
  )
}

function AgentPromptCliToolRow({
  tool,
  onClick,
}: {
  tool: Extract<AgentTool, { kind: 'cli' }>
  onClick: () => void
}) {
  const { t } = useTranslation(['agentV2'])

  return (
    <button
      type="button"
      {...agentPromptSlashMenuItemProps}
      className="flex h-7 w-full items-center gap-1 rounded-md text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
      onClick={onClick}
    >
      <span className="flex min-w-0 flex-1 items-center gap-1.5 py-1 ps-2 pe-8">
        <span className="flex size-5 shrink-0 items-center justify-center rounded-md border-[0.5px] border-effects-icon-border bg-background-default-dodge">
          <span aria-hidden className="i-ri-terminal-box-line size-3.5 text-text-tertiary" />
        </span>
        <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
          {tool.name}
        </span>
        <span className="shrink-0 system-xs-regular text-text-quaternary">
          {t(($) => $['agentDetail.configure.tools.toolTabs.cli'])}
        </span>
      </span>
    </button>
  )
}

function AgentPromptKnowledgeRows({
  knowledgeRetrievals,
  onInsertToken,
}: {
  knowledgeRetrievals: AgentKnowledgeRetrievalItem[]
  onInsertToken: (token: string) => void
}) {
  const { t } = useTranslation(['agentV2'])

  return (
    <>
      {knowledgeRetrievals.map((retrieval) => (
        <AgentPromptSubmenuRow
          key={retrieval.id}
          icon="i-ri-book-open-line"
          label={getKnowledgeRetrievalName(retrieval, t)}
          onClick={() =>
            onInsertToken(
              createReferenceToken(
                'knowledge',
                retrieval.id,
                getKnowledgeRetrievalName(retrieval, t),
              ),
            )
          }
        />
      ))}
    </>
  )
}

function getKnowledgeRetrievalName(
  retrieval: AgentKnowledgeRetrievalItem,
  t: TFunction<['agentV2']>,
) {
  const nameKey = retrieval.nameKey
  return retrieval.name ?? (nameKey ? t(($) => $[nameKey]) : retrieval.id)
}

function AgentPromptSubmenuRow({
  icon,
  label,
  depth = 0,
  hasChildren = false,
  onClick,
}: {
  icon?: ReactNode
  label: string
  depth?: number
  hasChildren?: boolean
  onClick: () => void
}) {
  const indent = depth === 0 ? 'pl-3' : depth === 1 ? 'pl-8' : 'pl-12'

  return (
    <button
      type="button"
      {...agentPromptSlashMenuItemProps}
      className="flex h-6 w-full items-center gap-1 rounded-md text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-hidden data-agent-prompt-menu-active:bg-state-base-hover"
      onClick={onClick}
    >
      <span className={`flex min-w-0 flex-1 items-center gap-1 ${indent} pe-2`}>
        {typeof icon === 'string' && (
          <span aria-hidden className={`${icon} size-4 shrink-0 text-text-secondary`} />
        )}
        {typeof icon !== 'string' && icon}
        <span className="min-w-0 flex-1 truncate system-sm-regular text-text-secondary">
          {label}
        </span>
      </span>
      {hasChildren && (
        <span
          aria-hidden
          className="me-1.5 i-ri-arrow-right-s-line size-4 shrink-0 text-text-tertiary"
        />
      )}
    </button>
  )
}
