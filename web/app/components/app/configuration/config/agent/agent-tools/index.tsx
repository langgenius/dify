'use client'
import type { Collection } from '@/app/components/tools/types'
import type { ToolDefaultValue } from '@/app/components/workflow/block-selector/types'
import type { AgentTool } from '@/types/app'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { memo, useCallback, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Panel from '@/app/components/app/configuration/base/feature-panel'
import { OperationButton } from '@/app/components/app/configuration/base/operation-button'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { parseToolProviderType } from '@/app/components/tools/provider-type'
import { CollectionType } from '@/app/components/tools/types'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import {
  addDefaultValue,
  toolParametersToFormSchemas,
} from '@/app/components/tools/utils/to-form-schema'
import ToolPicker from '@/app/components/workflow/block-selector/tool-picker'
import { MAX_TOOLS_NUM } from '@/config'
import { useDebugConfigurationContext } from '@/context/debug-configuration'
import { consoleQuery } from '@/service/console'
import { writeTextToClipboard } from '@/utils/clipboard'
import { matchesProviderReference } from '@/utils/provider-reference'
import { useFormattingChangedDispatcher } from '../../../debug/hooks'
import { SettingBuiltInToolContent } from './setting-built-in-tool'

type AgentToolWithMoreInfo = (AgentTool & { icon: any; collection?: Collection }) | null
const AgentTools = () => {
  const toolNameLabelId = useId()
  const toolsLabelId = useId()

  const { t } = useTranslation(['appDebug', 'common', 'tools'])
  const [isShowChooseTool, setIsShowChooseTool] = useState(false)
  const { readonly, modelConfig, setModelConfig } = useDebugConfigurationContext()
  const { data: buildInTools } = useQuery(
    consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: customTools } = useQuery(
    consoleQuery.workspaces.current.tools.api.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const { data: workflowTools } = useQuery(
    consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
      select: selectToolsWithProvider,
    }),
  )
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const collectionList = useMemo(() => {
    const allTools = [
      ...(buildInTools || []),
      ...(customTools || []),
      ...(workflowTools || []),
      ...(mcpTools || []),
    ]
    return allTools
  }, [buildInTools, customTools, workflowTools, mcpTools])

  const formattingChangedDispatcher = useFormattingChangedDispatcher()
  const [currentTool, setCurrentTool] = useState<AgentToolWithMoreInfo>(null)
  const [isShowSettingTool, setIsShowSettingTool] = useState(false)
  const tools = ((modelConfig?.agentConfig?.tools as AgentTool[]) || []).map((item) => {
    const collection = collectionList.find(
      (collection) =>
        matchesProviderReference(collection, item.provider_id) &&
        collection.type === item.provider_type,
    )
    const icon = collection?.icon
    return {
      ...item,
      icon,
      collection,
    }
  })
  const handleToolSettingChange = (value: Record<string, any>) => {
    const newModelConfig = produce(modelConfig, (draft) => {
      const tool = draft.agentConfig.tools.find(
        (item) =>
          item.provider_id === currentTool?.provider_id &&
          item.tool_name === currentTool?.tool_name,
      )
      if (tool) (tool as AgentTool).tool_parameters = value
    })
    setModelConfig(newModelConfig)
    setIsShowSettingTool(false)
    formattingChangedDispatcher()
  }

  const [isDeleting, setIsDeleting] = useState<number>(-1)
  const getDeleteToolLabel = (tool: AgentTool) =>
    `${t(($) => $['operation.delete'], { ns: 'common' })} ${tool.tool_label || tool.tool_name}`
  const getToolValue = (tool: ToolDefaultValue) => {
    const currToolInCollections = collectionList.find((c) =>
      matchesProviderReference(c, tool.provider_id),
    )
    const currToolWithConfigs = currToolInCollections?.tools.find((t) => t.name === tool.tool_name)
    const formSchemas = currToolWithConfigs
      ? toolParametersToFormSchemas(currToolWithConfigs.parameters)
      : []
    const paramsWithDefaultValue = addDefaultValue(tool.params, formSchemas)
    const providerType = parseToolProviderType(tool.provider_type)
    return {
      provider_id: tool.provider_id,
      provider_type: providerType,
      provider_name: tool.provider_name,
      tool_name: tool.tool_name,
      tool_label: tool.tool_label,
      tool_parameters: paramsWithDefaultValue,
      notAuthor: !tool.is_team_authorization,
      enabled: true,
      type: providerType,
    }
  }
  const handleSelectTool = (tool: ToolDefaultValue) => {
    const newModelConfig = produce(modelConfig, (draft) => {
      draft.agentConfig.tools.push(getToolValue(tool))
    })
    setModelConfig(newModelConfig)
  }

  const handleSelectMultipleTool = (tool: ToolDefaultValue[]) => {
    const newModelConfig = produce(modelConfig, (draft) => {
      draft.agentConfig.tools.push(...tool.map(getToolValue))
    })
    setModelConfig(newModelConfig)
  }
  const getProviderShowName = (item: AgentTool) => {
    const type = item.provider_type
    if (type === CollectionType.builtIn) return item.provider_name.split('/').pop()
    return item.provider_name
  }

  const handleAuthorizationItemClick = useCallback(
    (credentialId: string) => {
      const newModelConfig = produce(modelConfig, (draft) => {
        const tool = draft.agentConfig.tools.find(
          (item) =>
            item.provider_id === currentTool?.provider_id &&
            item.tool_name === currentTool?.tool_name,
        )
        if (tool) (tool as AgentTool).credential_id = credentialId
      })
      setCurrentTool({
        ...currentTool,
        credential_id: credentialId,
      } as any)
      setModelConfig(newModelConfig)
      formattingChangedDispatcher()
    },
    [currentTool, modelConfig, setModelConfig, formattingChangedDispatcher],
  )

  return (
    <>
      <Panel
        className={cn('mt-2', tools.length === 0 && 'pb-2')}
        noBodySpacing={tools.length === 0}
        title={
          <div className="flex items-center">
            <h2 id={toolsLabelId} className="me-1">
              {t(($) => $['agent.tools.name'], { ns: 'appDebug' })}
            </h2>
            <Infotip>
              <InfotipTrigger aria-labelledby={toolsLabelId} />
              <InfotipContent aria-labelledby={toolsLabelId}>
                {t(($) => $['agent.tools.description'], { ns: 'appDebug' })}
              </InfotipContent>
            </Infotip>
          </div>
        }
        headerRight={
          <div className="flex items-center">
            <div className="text-xs leading-4.5 font-normal text-text-tertiary">
              {tools.filter((item) => !!item.enabled).length}/{tools.length}
              &nbsp;
              {t(($) => $['agent.tools.enabled'], { ns: 'appDebug' })}
            </div>
            {tools.length < MAX_TOOLS_NUM && !readonly && (
              <>
                <div className="ms-3 me-1 h-3.5 w-px bg-divider-regular"></div>
                <ToolPicker
                  trigger={<OperationButton operation="add" />}
                  isShow={isShowChooseTool}
                  onShowChange={setIsShowChooseTool}
                  disabled={false}
                  supportAddCustomTool
                  onSelect={handleSelectTool}
                  onSelectMultiple={handleSelectMultipleTool}
                  selectedTools={tools}
                />
              </>
            )}
          </div>
        }
      >
        <div
          className={cn(
            'grid grid-cols-1 items-center gap-1 2xl:grid-cols-2',
            readonly && 'cursor-not-allowed grid-cols-2',
          )}
        >
          {tools.map((item: AgentTool & { icon: any; collection?: Collection }, index) => (
            <div
              key={index}
              className={cn(
                'cursor group relative flex w-full items-center justify-between rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg p-1.5 pe-2 shadow-xs last-of-type:mb-0 hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-sm',
                isDeleting === index &&
                  'border-state-destructive-border hover:bg-state-destructive-hover',
              )}
            >
              <div className="flex w-0 grow items-center">
                {item.isDeleted && (
                  <span aria-hidden className="i-custom-public-other-default-tool-icon size-5" />
                )}
                {!item.isDeleted && (
                  <PluginIdentityIcon
                    size={20}
                    emojiSize={16}
                    src={item.icon}
                    darkSrc={item.collection?.icon_dark}
                    category={
                      (item.collection?.type ?? item.provider_type) === 'mcp' ? 'mcp' : 'tool'
                    }
                    className={cn((item.notAuthor || !item.enabled) && 'opacity-50')}
                  />
                )}
                <div
                  className={cn(
                    'ms-1.5 flex w-0 grow items-center truncate system-xs-regular',
                    item.isDeleted || item.notAuthor || !item.enabled ? 'opacity-50' : '',
                  )}
                >
                  <span className="pe-1.5 system-xs-medium text-text-secondary">
                    {getProviderShowName(item)}
                  </span>
                  <span className="text-text-tertiary">{item.tool_label}</span>
                  {!item.isDeleted && !readonly && (
                    <Infotip>
                      <InfotipTrigger
                        aria-label={item.tool_name}
                        className="ms-0.5 opacity-0 group-hover:opacity-100 focus-visible:opacity-100"
                      />
                      <InfotipContent
                        aria-labelledby={`${toolNameLabelId}-${index}`}
                        className="w-55"
                      >
                        <div id={`${toolNameLabelId}-${index}`} className="mb-1.5">
                          {item.tool_name}
                        </div>
                        <div className="mb-1.5 text-text-tertiary">
                          {t(($) => $.toolNameUsageTip, { ns: 'tools' })}
                        </div>
                        <button
                          type="button"
                          className="rounded-sm border-none bg-transparent p-0 text-start text-text-accent outline-hidden hover:underline focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid"
                          onClick={() => void writeTextToClipboard(item.tool_name)}
                        >
                          {t(($) => $.copyToolName, { ns: 'tools' })}
                        </button>
                      </InfotipContent>
                    </Infotip>
                  )}
                </div>
              </div>
              <div className="ms-1 flex shrink-0 items-center">
                {item.isDeleted && (
                  <div className="me-2 flex items-center">
                    <Popover>
                      <PopoverTrigger
                        openOnHover
                        aria-label={t(($) => $.toolRemoved, { ns: 'tools' })}
                        render={
                          <button type="button" className="me-1 rounded-md p-1 hover:bg-black/5">
                            <span
                              aria-hidden
                              className="i-custom-vender-solid-alertsAndFeedback-alert-triangle h-4 w-4 text-[#F79009]"
                            />
                          </button>
                        }
                      />
                      <PopoverContent className="px-3 py-2 system-xs-regular text-text-tertiary">
                        {t(($) => $.toolRemoved, { ns: 'tools' })}
                      </PopoverContent>
                    </Popover>
                    <button
                      type="button"
                      aria-label={getDeleteToolLabel(item)}
                      className="rounded-md border-none bg-transparent p-1 text-text-tertiary outline-hidden hover:text-text-destructive focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid"
                      onClick={() => {
                        const newModelConfig = produce(modelConfig, (draft) => {
                          draft.agentConfig.tools.splice(index, 1)
                        })
                        setModelConfig(newModelConfig)
                        formattingChangedDispatcher()
                      }}
                      onMouseOver={() => setIsDeleting(index)}
                      onFocus={() => setIsDeleting(index)}
                      onMouseLeave={() => setIsDeleting(-1)}
                      onBlur={() => setIsDeleting(-1)}
                    >
                      <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
                    </button>
                  </div>
                )}
                {!item.isDeleted && !readonly && (
                  <div className="me-2 hidden items-center gap-1 group-focus-within:flex group-hover:flex">
                    {!item.notAuthor && (
                      <Tooltip>
                        <TooltipTrigger
                          render={
                            <button
                              type="button"
                              className="rounded-md p-1 outline-hidden hover:bg-black/5 focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid"
                              aria-label={t(($) => $['setBuiltInTools.infoAndSetting'], {
                                ns: 'tools',
                              })}
                              onClick={() => {
                                setCurrentTool(item)
                                setIsShowSettingTool(true)
                              }}
                            >
                              <span
                                aria-hidden="true"
                                className="i-ri-equalizer-2-line size-4 text-text-tertiary"
                              />
                            </button>
                          }
                        />
                        <TooltipContent>
                          {t(($) => $['setBuiltInTools.infoAndSetting'], { ns: 'tools' })}
                        </TooltipContent>
                      </Tooltip>
                    )}
                    <button
                      type="button"
                      aria-label={getDeleteToolLabel(item)}
                      className="rounded-md border-none bg-transparent p-1 text-text-tertiary outline-hidden hover:text-text-destructive focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-hover focus-visible:outline-solid"
                      onClick={() => {
                        const newModelConfig = produce(modelConfig, (draft) => {
                          draft.agentConfig.tools.splice(index, 1)
                        })
                        setModelConfig(newModelConfig)
                        formattingChangedDispatcher()
                      }}
                      onMouseOver={() => setIsDeleting(index)}
                      onFocus={() => setIsDeleting(index)}
                      onMouseLeave={() => setIsDeleting(-1)}
                      onBlur={() => setIsDeleting(-1)}
                    >
                      <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
                    </button>
                  </div>
                )}
                <div className={cn(item.isDeleted && 'opacity-50')}>
                  {!item.notAuthor && (
                    <Switch
                      checked={item.isDeleted ? false : item.enabled}
                      disabled={item.isDeleted || readonly}
                      size="md"
                      onCheckedChange={(enabled) => {
                        const newModelConfig = produce(modelConfig, (draft) => {
                          ;(draft.agentConfig.tools[index] as any).enabled = enabled
                        })
                        setModelConfig(newModelConfig)
                        formattingChangedDispatcher()
                      }}
                    />
                  )}
                  {item.notAuthor && (
                    <Button
                      variant="secondary"
                      disabled={readonly}
                      size="sm"
                      onClick={() => {
                        setCurrentTool(item)
                        setIsShowSettingTool(true)
                      }}
                    >
                      {t(($) => $.notAuthorized, { ns: 'tools' })}
                      <StatusDot status="warning" />
                    </Button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      </Panel>
      <Sheet
        open={isShowSettingTool}
        onOpenChange={setIsShowSettingTool}
        onOpenChangeComplete={(open) => {
          if (!open) setCurrentTool(null)
        }}
      >
        <SheetContent className="w-105">
          {currentTool?.collection && currentTool.tool_name && (
            <SettingBuiltInToolContent
              toolName={currentTool.tool_name}
              setting={currentTool.tool_parameters}
              collection={currentTool.collection}
              onSave={handleToolSettingChange}
              credentialId={currentTool.credential_id}
              onAuthorizationItemClick={handleAuthorizationItemClick}
            />
          )}
        </SheetContent>
      </Sheet>
    </>
  )
}
export default memo(AgentTools)
