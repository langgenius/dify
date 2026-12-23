'use client'

import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { Ref } from 'react'
import type { AgentToolPublishIssue } from '../../tool-provider-catalog'
import type { AgentOrchestrateAddActionOptions } from '../add-actions-context'
import type { RemoveProviderToolPayload } from './provider-tool/item'
import type { ToolSettingTarget } from './types'
import type { ToolDefaultValue, ToolValue } from '@/app/components/workflow/block-selector/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import type {
  AgentCliTool,
  AgentProviderTool,
  AgentTool,
} from '@/features/agent-v2/agent-composer/form-state'
import type { AgentProviderToolDefaultValue } from '@/features/agent-v2/agent-composer/store-modules/tools'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useAtomValue, useSetAtom } from 'jotai'
import { memo, useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { parseToolProviderType } from '@/app/components/tools/provider-type'
import { CollectionType } from '@/app/components/tools/types'
import { checkToolSettings } from '@/app/components/tools/utils/agent-settings'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { ToolPickerContent } from '@/app/components/workflow/block-selector/tool-picker'
import { useGetLanguage } from '@/context/i18n'
import { agentComposerKnowledgeRetrievalsAtom } from '@/features/agent-v2/agent-composer/store-modules/knowledge'
import {
  addProviderToolsAtom,
  agentComposerToolsAtom,
  agentComposerToolSettingsAtom,
  setProviderToolCredentialAtom,
} from '@/features/agent-v2/agent-composer/store-modules/tools'
import { ENABLE_AGENT_CLI_TOOLS } from '@/features/agent-v2/agent-editor/feature-flags'
import { consoleQuery } from '@/service/console'
import { invalidateInstalledPluginList } from '@/service/plugin-refresh'
import {
  createAgentToolProviderCatalog,
  getAgentProviderPluginId,
  getAgentProviderToolDisplayName,
  getAgentProviderToolIcon,
  getAgentToolPublishIssues,
  getLocalizedText,
  getProviderCredentialType,
  getProviderCredentialVariant,
  useAgentToolPresentation,
  useAgentToolProviderCatalog,
} from '../../tool-provider-catalog'
import {
  useAgentOrchestrateAddActions,
  useRegisterAgentOrchestrateAddAction,
} from '../add-actions-context'
import { ConfigureSectionAddButton } from '../common/add-button'
import { ConfigureSectionEmpty } from '../common/empty'
import { ConfigureSection } from '../common/section'
import { AgentConfigureTipContent } from '../common/tip-content'
import { useAgentOrchestrateReadOnly } from '../read-only-context'
import { CliToolDialogContent } from './cli-tool/dialog'
import { AgentCliToolItem } from './cli-tool/item'
import {
  useCliToolDialogSurface,
  useProviderToolSettingsSurface,
  useSelectedProviderTools,
} from './hooks'
import { ProviderToolSettingsDialog } from './provider-tool/dialog'
import { AgentProviderToolItem } from './provider-tool/item'

type DisplayAgentProviderTool = AgentProviderTool & {
  isInstalled?: boolean
  isPlanLocked?: boolean
}

type DisplayAgentTool = AgentCliTool | DisplayAgentProviderTool

const AgentToolItem = memo(
  ({
    tool,
    onConfigureAction,
    onDeleteCliTool,
    removeProviderDialog,
    onDeleteProviderToolAction,
    onEditCliTool,
    onCredentialChange,
    onPluginInstalled,
    defaultExpanded = false,
    issues,
  }: {
    tool: DisplayAgentTool
    onConfigureAction: (target: ToolSettingTarget) => void
    onDeleteCliTool: (toolId: string) => void
    removeProviderDialog?: AlertDialogHandle<RemoveProviderToolPayload>
    onDeleteProviderToolAction: (toolId: string, actionId: string) => void
    onEditCliTool: (tool: AgentCliTool) => void
    onCredentialChange: (
      toolId: string,
      credentialId?: string,
      credentialType?: AgentProviderTool['credentialType'],
    ) => void
    onPluginInstalled: () => void
    defaultExpanded?: boolean
    issues?: AgentToolPublishIssue[]
  }) => {
    const [isExpanded, setIsExpanded] = useState(defaultExpanded)

    const handleRemoveProviderAction = useCallback(
      (actionId: string) => {
        onDeleteProviderToolAction(tool.id, actionId)
      },
      [onDeleteProviderToolAction, tool.id],
    )

    const handleDeleteCliTool = useCallback(() => {
      onDeleteCliTool(tool.id)
    }, [onDeleteCliTool, tool.id])

    const handleEditCliTool = useCallback(() => {
      if (tool.kind === 'cli') onEditCliTool(tool)
    }, [onEditCliTool, tool])

    const handleCredentialChange = useCallback(
      (credentialId?: string, credentialType?: AgentProviderTool['credentialType']) => {
        onCredentialChange(tool.id, credentialId, credentialType)
      },
      [onCredentialChange, tool.id],
    )

    if (tool.kind === 'provider') {
      return (
        <AgentProviderToolItem
          tool={tool}
          issues={issues}
          isInstalled={tool.isInstalled}
          isPlanLocked={tool.isPlanLocked}
          isExpanded={isExpanded}
          onOpenChange={setIsExpanded}
          onConfigureAction={onConfigureAction}
          onRemoveAction={handleRemoveProviderAction}
          removeProviderDialog={removeProviderDialog}
          onCredentialChange={handleCredentialChange}
          onInstall={onPluginInstalled}
        />
      )
    }

    return (
      <AgentCliToolItem tool={tool} onDelete={handleDeleteCliTool} onEdit={handleEditCliTool} />
    )
  },
)

function getDisplayCredentialType(
  tool: AgentProviderTool,
  providerCredentialType: AgentProviderTool['credentialType'],
) {
  if (!providerCredentialType) return undefined

  if (providerCredentialType === 'oauth2' && tool.credentialType === 'unauthorized')
    return 'oauth2' as const

  return tool.credentialType ?? providerCredentialType
}

function useDisplayTools(
  tools: AgentTool[],
  providerById: Map<string, ToolWithProvider>,
  resolvedProviderTypes: Set<AgentProviderTool['providerType']>,
  toolPresentation: {
    language: string
    marketplacePluginById?: ReturnType<typeof useAgentToolPresentation>['marketplacePluginById']
  },
) {
  const { language, marketplacePluginById } = toolPresentation

  return useMemo(() => {
    return tools.map((tool): DisplayAgentTool => {
      if (tool.kind !== 'provider') return tool

      const provider = providerById.get(tool.id) ?? providerById.get(tool.name)

      if (!provider) {
        const providerPluginId = getAgentProviderPluginId(tool)
        const marketplacePlugin = marketplacePluginById?.get(providerPluginId)

        return {
          ...tool,
          isInstalled: resolvedProviderTypes.has(tool.providerType) ? false : undefined,
          pluginId: tool.pluginId ?? providerPluginId,
          pluginUniqueIdentifier:
            tool.pluginUniqueIdentifier ?? marketplacePlugin?.latest_package_identifier,
          displayName: getAgentProviderToolDisplayName({
            language,
            marketplacePlugin,
            tool,
          }),
          icon: getAgentProviderToolIcon(tool),
        }
      }

      const providerToolByName = new Map(
        (provider.tools ?? []).map((providerTool) => [providerTool.name, providerTool]),
      )
      const providerCredentialType = getProviderCredentialType(provider)

      return {
        ...tool,
        isInstalled: true,
        isPlanLocked:
          tool.providerType === CollectionType.workflow &&
          provider.workflow_app_status === 'disabled',
        displayName: getAgentProviderToolDisplayName({ language, provider, tool }),
        icon: getAgentProviderToolIcon(tool, provider),
        iconDark: tool.iconDark ?? provider.icon_dark,
        providerType: tool.providerType,
        allowDelete: tool.allowDelete ?? provider.allow_delete,
        credentialKey: providerCredentialType
          ? (tool.credentialKey ?? 'agentDetail.configure.tools.credential.authOne')
          : undefined,
        credentialType: getDisplayCredentialType(tool, providerCredentialType),
        credentialVariant: getProviderCredentialVariant(tool, provider, providerCredentialType),
        actions: tool.actions.map((action) => {
          const providerTool = providerToolByName.get(action.toolName)

          if (!providerTool) return action

          return {
            ...action,
            name:
              action.name === action.toolName
                ? (getLocalizedText(providerTool.label, language) ?? action.name)
                : action.name,
            description:
              action.description || getLocalizedText(providerTool.description, language) || '',
          }
        }),
      } satisfies DisplayAgentProviderTool
    })
  }, [language, marketplacePluginById, providerById, resolvedProviderTypes, tools])
}

function AddToolMenuItem({
  badge,
  description,
  iconClassName,
  label,
  onClick,
}: {
  badge?: string
  description: string
  iconClassName: string
  label: string
  onClick?: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-start gap-2 rounded-lg py-2 ps-2 pe-3 text-start hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
    >
      <span
        aria-hidden
        className={cn('mt-0.5 size-4 shrink-0 text-text-secondary', iconClassName)}
      />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-1">
          <span className="truncate system-sm-semibold text-text-secondary" title={label}>
            {label}
          </span>
          {badge && <Badge>{badge}</Badge>}
        </span>
        <span className="system-xs-regular text-text-tertiary">{description}</span>
      </span>
    </button>
  )
}

type AddToolMenuView = 'menu' | 'tool-picker'

// CLI tools are not available yet, so open the tool picker directly for now.
// Switch this back to 'menu' when the CLI tool entry returns.
const addToolDefaultView = 'tool-picker' satisfies AddToolMenuView

function AddToolMenuPanel({
  onAddCliTool,
  onAddTools,
  onClose,
  selectedTools,
}: {
  onAddCliTool: () => void
  onAddTools: (tools: AgentProviderToolDefaultValue[]) => void
  onClose: () => void
  selectedTools: ToolValue[]
}) {
  const { t } = useTranslation(['agentV2'])
  const [view, setView] = useState<AddToolMenuView>(addToolDefaultView)
  const { providerById } = useAgentToolProviderCatalog()

  const openToolPicker = useCallback(() => {
    setView('tool-picker')
  }, [])

  const openCliToolDialog = useCallback(() => {
    onClose()
    onAddCliTool()
  }, [onAddCliTool, onClose])

  const toAgentToolDefaultValue = useCallback(
    (tool: ToolDefaultValue): AgentProviderToolDefaultValue => ({
      ...tool,
      provider_type: parseToolProviderType(tool.provider_type),
      allowDelete: (
        providerById.get(tool.provider_id) ??
        providerById.get(tool.provider_name) ??
        (tool.plugin_id ? providerById.get(tool.plugin_id) : undefined)
      )?.allow_delete,
      credentialType: getProviderCredentialType(
        providerById.get(tool.provider_id) ??
          providerById.get(tool.provider_name) ??
          (tool.plugin_id ? providerById.get(tool.plugin_id) : undefined),
      ),
      credentialRequired: !!getProviderCredentialType(
        providerById.get(tool.provider_id) ??
          providerById.get(tool.provider_name) ??
          (tool.plugin_id ? providerById.get(tool.plugin_id) : undefined),
      ),
    }),
    [providerById],
  )

  const handleSelectTool = useCallback(
    (tool: ToolDefaultValue) => {
      onAddTools([toAgentToolDefaultValue(tool)])
    },
    [onAddTools, toAgentToolDefaultValue],
  )

  const handleSelectMultipleTools = useCallback(
    (tools: ToolDefaultValue[]) => {
      onAddTools(tools.map(toAgentToolDefaultValue))
    },
    [onAddTools, toAgentToolDefaultValue],
  )

  if (view === 'menu') {
    return (
      <div className="w-70 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg backdrop-blur-[5px]">
        <AddToolMenuItem
          iconClassName="i-ri-box-3-line"
          label={t(($) => $['agentDetail.configure.tools.addMenu.tool.label'])}
          description={t(($) => $['agentDetail.configure.tools.addMenu.tool.description'])}
          onClick={openToolPicker}
        />
        {ENABLE_AGENT_CLI_TOOLS && (
          <AddToolMenuItem
            iconClassName="i-ri-terminal-box-line"
            label={t(($) => $['agentDetail.configure.tools.addMenu.cliTool.label'])}
            badge={t(($) => $['agentDetail.configure.tools.addMenu.cliTool.badge'])}
            description={t(($) => $['agentDetail.configure.tools.addMenu.cliTool.description'])}
            onClick={openCliToolDialog}
          />
        )}
      </div>
    )
  }

  return (
    <div className="w-100 overflow-hidden">
      <ToolPickerContent
        focusSearchOnMount
        panelClassName="w-full overflow-hidden"
        supportAddCustomTool
        selectedTools={selectedTools}
        onSelect={handleSelectTool}
        onSelectMultiple={handleSelectMultipleTools}
      />
    </div>
  )
}

function AddToolMenu({
  triggerRef,
  onAddCliTool,
  onAddTools,
  selectedTools,
}: {
  triggerRef?: Ref<HTMLButtonElement>
  onAddCliTool: () => void
  onAddTools: (tools: AgentProviderToolDefaultValue[]) => void
  selectedTools: ToolValue[]
}) {
  const { t } = useTranslation(['agentV2'])
  const actionsRef = useRef<PopoverActions>(null)
  const handleClose = useCallback(() => {
    actionsRef.current?.close()
  }, [])

  return (
    <Popover actionsRef={actionsRef}>
      <PopoverTrigger
        render={
          <ConfigureSectionAddButton
            ref={triggerRef}
            ariaLabel={t(($) => $['agentDetail.configure.tools.add'])}
            className="data-popup-open:bg-state-base-hover"
          />
        }
      />
      <PopoverContent
        side="top"
        align="end"
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none"
      >
        <AddToolMenuPanel
          onAddCliTool={onAddCliTool}
          onAddTools={onAddTools}
          onClose={handleClose}
          selectedTools={selectedTools}
        />
      </PopoverContent>
    </Popover>
  )
}

export function AgentTools() {
  const addToolButtonRef = useRef<HTMLButtonElement>(null)
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const readOnly = useAgentOrchestrateReadOnly()
  const setProviderToolCredential = useSetAtom(setProviderToolCredentialAtom)
  const queryClient = useQueryClient()
  const catalog = useAgentToolProviderCatalog()
  const { providerById, resolvedProviderTypes } = catalog
  const knowledgeRetrievals = useAtomValue(agentComposerKnowledgeRetrievalsAtom)
  const toolSettings = useAtomValue(agentComposerToolSettingsAtom)
  const addActions = useAgentOrchestrateAddActions()
  const tools = useAtomValue(agentComposerToolsAtom)
  const issues = getAgentToolPublishIssues(tools, catalog, { toolSettings, knowledgeRetrievals })
  const selectedTools = useSelectedProviderTools()
  const addTools = useSetAtom(addProviderToolsAtom)
  const [removeProviderDialog] = useState(() =>
    createAlertDialogHandle<RemoveProviderToolPayload>(),
  )
  const {
    settingTarget,
    setSettingTarget,
    deleteProviderTool,
    deleteProviderToolAction,
    closeProviderSettingsDialog,
  } = useProviderToolSettingsSurface()
  const { cliToolDialog, deleteCliTool, openCliToolDialog, editCliTool, handleCliDialogSave } =
    useCliToolDialogSurface()
  const handleProviderCredentialChange = useCallback(
    (
      toolId: string,
      credentialId?: string,
      credentialType?: AgentProviderTool['credentialType'],
    ) => {
      setProviderToolCredential({ toolId, credentialId, credentialType })
    },
    [setProviderToolCredential],
  )
  const handlePluginInstalled = useCallback(() => {
    void invalidateInstalledPluginList(queryClient, PluginCategoryEnum.tool)
  }, [queryClient])
  const visibleTools = useMemo(
    () => (ENABLE_AGENT_CLI_TOOLS ? tools : tools.filter((tool) => tool.kind !== 'cli')),
    [tools],
  )
  const toolPresentation = useAgentToolPresentation(visibleTools, {
    providerById,
    resolvedProviderTypes,
  })
  const displayTools = useDisplayTools(
    visibleTools,
    providerById,
    resolvedProviderTypes,
    toolPresentation,
  )
  /*
   * knip-ignore-start
   * Keep this disabled sync logic while backend credential snapshots are being investigated.
   * Re-enabling it writes catalog-derived credential metadata into the composer draft on page entry.
   * That can mark a published agent as locally dirty before the user changes anything.
   *
   * const displayToolById = useMemo(
   *   () => new Map(displayTools.map(tool => [tool.id, tool])),
   *   [displayTools],
   * )
   *
   * useEffect(() => {
   *   if (readOnly)
   *     return
   *
   *   let shouldSyncCredentials = false
   *   const nextTools = tools.map((tool) => {
   *     const displayTool = displayToolById.get(tool.id)
   *
   *     if (tool.kind !== 'provider' || displayTool?.kind !== 'provider')
   *       return tool
   *
   *     if (
   *       tool.allowDelete === displayTool.allowDelete
   *       && tool.credentialKey === displayTool.credentialKey
   *       && tool.credentialType === displayTool.credentialType
   *       && tool.credentialVariant === displayTool.credentialVariant
   *     ) {
   *       return tool
   *     }
   *
   *     shouldSyncCredentials = true
   *     return {
   *       ...tool,
   *       allowDelete: displayTool.allowDelete,
   *       credentialKey: displayTool.credentialKey,
   *       credentialType: displayTool.credentialType,
   *       credentialVariant: displayTool.credentialVariant,
   *     }
   *   })
   *
   *   if (shouldSyncCredentials)
   *     setTools(nextTools)
   * }, [displayToolById, readOnly, setTools, tools])
   * knip-ignore-end
   */
  const promptAddCallbackRef = useRef<AgentOrchestrateAddActionOptions['onAdded']>(undefined)
  const openCliToolDialogFromPrompt = useCallback(
    (options?: AgentOrchestrateAddActionOptions) => {
      promptAddCallbackRef.current = options?.onAdded
      openCliToolDialog()
    },
    [openCliToolDialog],
  )
  useRegisterAgentOrchestrateAddAction(
    'cli',
    ENABLE_AGENT_CLI_TOOLS ? openCliToolDialogFromPrompt : () => {},
  )

  const toolsListId = 'agent-configure-tools-list'
  const settingTargetTool = settingTarget
    ? tools.find((tool) => tool.kind === 'provider' && tool.id === settingTarget.toolId)
    : undefined
  const settingTargetCollection = settingTarget
    ? (providerById.get(settingTarget.toolId) ??
      providerById.get(settingTargetTool?.name ?? settingTarget.toolId))
    : undefined

  return (
    <>
      <ConfigureSection
        label={t(($) => $['agentDetail.configure.tools.label'])}
        labelId="agent-configure-tools-label"
        panelId={toolsListId}
        tip={<AgentConfigureTipContent type="tools" />}
        panelContentClassName="flex flex-col gap-1"
        actions={
          !readOnly ? (
            <AddToolMenu
              triggerRef={addToolButtonRef}
              onAddCliTool={openCliToolDialog}
              onAddTools={(selected) => {
                addTools(selected)
                const [item] = selected
                if (!item || selected.length !== 1) return
                const provider = providerById.get(item.provider_id)
                const action = provider?.tools.find((entry) => entry.name === item.tool_name)
                if (!action) return
                if (
                  item.provider_id === 'knowledge_fs' &&
                  item.tool_name === 'create_research_task'
                ) {
                  if (
                    !knowledgeRetrievals.some(
                      (binding) => binding.controlSpaceId && !binding.isMissing,
                    )
                  )
                    addActions.knowledge?.()
                  return
                }
                if (
                  checkToolSettings(action.parameters, {}, { allowFirstOption: true }).some(
                    (issue) => !issue.warning,
                  )
                )
                  setSettingTarget({
                    toolId: item.provider_id,
                    actionId: `${item.provider_id}:${item.tool_name}`,
                  })
              }}
              selectedTools={selectedTools}
            />
          ) : undefined
        }
      >
        {displayTools.length === 0 ? (
          <ConfigureSectionEmpty
            title={t(($) => $['agentDetail.configure.tools.empty.title'])}
            description={t(($) => $['agentDetail.configure.tools.empty.description'])}
          />
        ) : (
          displayTools.map((tool) => (
            <AgentToolItem
              key={tool.id}
              tool={tool}
              issues={issues.filter((issue) => issue.tool.id === tool.id)}
              onConfigureAction={setSettingTarget}
              onDeleteCliTool={deleteCliTool}
              removeProviderDialog={removeProviderDialog}
              onDeleteProviderToolAction={deleteProviderToolAction}
              onEditCliTool={editCliTool}
              onCredentialChange={handleProviderCredentialChange}
              onPluginInstalled={handlePluginInstalled}
            />
          ))
        )}
      </ConfigureSection>
      <AlertDialog handle={removeProviderDialog}>
        {({ payload }) => (
          <AlertDialogContent finalFocus={addToolButtonRef}>
            {payload && (
              <>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    {t(($) => $['agentDetail.configure.tools.removeProvider'])}
                  </AlertDialogTitle>
                  <AlertDialogDescription>{payload.displayName}</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancelButton>
                    {tCommon(($) => $['operation.cancel'])}
                  </AlertDialogCancelButton>
                  <AlertDialogConfirmButton
                    onClick={() => {
                      deleteProviderTool(payload.toolId)
                      removeProviderDialog.close()
                    }}
                  >
                    {tCommon(($) => $['operation.remove'])}
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </>
            )}
          </AlertDialogContent>
        )}
      </AlertDialog>
      <ProviderToolSettingsDialog
        settingTarget={
          settingTargetCollection?.workflow_app_status === 'disabled' ? null : settingTarget
        }
        collection={settingTargetCollection}
        onRemove={deleteProviderToolAction}
        catalogStatus={
          issues.find((issue) => issue.tool.id === settingTarget?.toolId && issue.type === 'retry')
            ? 'retry'
            : issues.some(
                  (issue) => issue.tool.id === settingTarget?.toolId && issue.type === 'loading',
                )
              ? 'loading'
              : undefined
        }
        onClose={closeProviderSettingsDialog}
      />
      {ENABLE_AGENT_CLI_TOOLS && (
        <Dialog
          handle={cliToolDialog}
          disablePointerDismissal
          onOpenChange={(open) => {
            if (!open) promptAddCallbackRef.current = undefined
          }}
        >
          {({ payload }) => (
            <CliToolDialogContent
              mode={payload ? 'edit' : 'add'}
              tool={payload ?? null}
              onDeleteCliTool={deleteCliTool}
              onSaveCliTool={(tool) => {
                const onAdded = !payload ? promptAddCallbackRef.current : undefined
                promptAddCallbackRef.current = undefined
                handleCliDialogSave(tool)
                onAdded?.([tool])
              }}
            />
          )}
        </Dialog>
      )}
    </>
  )
}

export function AgentTemplateTools() {
  const { t } = useTranslation(['agentV2'])
  const language = useGetLanguage()
  const labelId = useId()
  const tools = useAtomValue(agentComposerToolsAtom)
  const visibleTools = ENABLE_AGENT_CLI_TOOLS ? tools : tools.filter((tool) => tool.kind !== 'cli')
  const providerTypes = new Set(
    visibleTools.filter((tool) => tool.kind === 'provider').map((tool) => tool.providerType),
  )
  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      enabled: providerTypes.has(CollectionType.builtIn) || providerTypes.has('plugin'),
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({
      enabled: providerTypes.has(CollectionType.custom),
      select: selectToolsWithProvider,
    }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      enabled: providerTypes.has(CollectionType.workflow),
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: providerTypes.has(CollectionType.mcp),
      select: selectToolsWithProvider,
    }),
  )
  const catalog = useMemo(
    () => createAgentToolProviderCatalog({ buildInTools, customTools, workflowTools, mcpTools }),
    [buildInTools, customTools, workflowTools, mcpTools],
  )
  const displayTools = useDisplayTools(
    visibleTools,
    catalog.providerById,
    catalog.resolvedProviderTypes,
    { language },
  )

  return (
    <ConfigureSection
      label={t(($) => $['agentDetail.configure.tools.label'])}
      labelId={labelId}
      tip={<AgentConfigureTipContent type="tools" />}
      panelContentClassName="flex flex-col gap-1"
    >
      {displayTools.length === 0 ? (
        <ConfigureSectionEmpty
          title={t(($) => $['agentDetail.configure.tools.empty.title'])}
          description={t(($) => $['agentDetail.configure.tools.empty.description'])}
        />
      ) : (
        displayTools.map((tool, index) => (
          <AgentToolItem
            key={tool.id}
            tool={tool.kind === 'provider' ? { ...tool, isInstalled: undefined } : tool}
            defaultExpanded={index === 0}
            onConfigureAction={noop}
            onDeleteCliTool={noop}
            onDeleteProviderToolAction={noop}
            onEditCliTool={noop}
            onCredentialChange={noop}
            onPluginInstalled={noop}
          />
        ))
      )}
    </ConfigureSection>
  )
}
