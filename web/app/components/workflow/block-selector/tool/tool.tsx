'use client'
import type { ReactNode } from 'react'
import type { ToolWithProvider } from '../../types'
import type { ToolDefaultValue, ToolValue } from '../types'
import type { ToolActionPreviewCardHandle } from './action-item'
import type { Tool as ToolType } from '@/app/components/tools/types'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useCallback, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNodePlanLimitMessage } from '@/app/components/billing/plan-limit/use-node-plan-limit-message'
import { CollectionType } from '@/app/components/tools/types'
import { useMCPToolAvailability } from '@/app/components/workflow/nodes/_base/components/use-mcp-tool-availability'
import { useGetLanguage } from '@/context/i18n'
import { getProviderReference, matchesProviderReference } from '@/utils/provider-reference'
import { basePath } from '@/utils/var'
import BlockIcon from '../../block-icon'
import McpToolNotSupportTooltip from '../../nodes/_base/components/mcp-tool-not-support-tooltip'
import { BlockEnum } from '../../types'
import { BlockSelectorRow } from '../block-selector-row'
import { ViewType } from '../types'
import ActionItem from './action-item'

const normalizeProviderIcon = (icon?: ToolWithProvider['icon']) => {
  if (!icon) return icon!
  if (
    typeof icon === 'string' &&
    basePath &&
    icon.startsWith('/') &&
    !icon.startsWith(`${basePath}/`)
  )
    return `${basePath}${icon}`
  return icon
}

function LockedWorkflowToolOption({ children }: { children: ReactNode }) {
  const message = useNodePlanLimitMessage()
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <BlockSelectorRow disabled aria-disabled aria-description={message}>
            {children}
          </BlockSelectorRow>
        }
      />
      <TooltipContent role="tooltip">{message}</TooltipContent>
    </Tooltip>
  )
}

type Props = {
  className?: string
  payload: ToolWithProvider
  previewCardHandle: ToolActionPreviewCardHandle
  viewType: ViewType
  hasSearchText: boolean
  onSelect: (type: BlockEnum, tool: ToolDefaultValue) => void
  canNotSelectMultiple?: boolean
  onSelectMultiple?: (type: BlockEnum, tools: ToolDefaultValue[]) => void
  selectedTools?: ToolValue[]
  isShowLetterIndex?: boolean
}

function Tool({
  className,
  payload,
  previewCardHandle,
  viewType,
  hasSearchText,
  onSelect,
  canNotSelectMultiple,
  onSelectMultiple,
  selectedTools,
}: Props) {
  const { t } = useTranslation(['tools', 'workflow'])
  const { allowed: isMCPToolAllowed } = useMCPToolAvailability()
  const language = useGetLanguage()
  const isFlatView = viewType === ViewType.flat
  const notShowProvider = payload.type === CollectionType.workflow
  const isPlanDisabled = notShowProvider && payload.workflow_app_status === 'disabled'
  const actions = payload.tools
  const panelId = useId()
  const [open, setOpen] = useState(hasSearchText)
  const [previousHasSearchText, setPreviousHasSearchText] = useState(hasSearchText)
  const isMCPTool = payload.type === CollectionType.mcp
  const isShowCanNotChooseMCPTip = !isMCPToolAllowed && isMCPTool
  const normalizedIcon = useMemo<ToolWithProvider['icon']>(() => {
    return normalizeProviderIcon(payload.icon) ?? payload.icon
  }, [payload.icon])
  const normalizedIconDark = useMemo(() => {
    if (!payload.icon_dark) return undefined!
    return normalizeProviderIcon(payload.icon_dark) ?? payload.icon_dark
  }, [payload.icon_dark])
  const getIsDisabled = useCallback(
    (tool: ToolType) => {
      if (!selectedTools || !selectedTools.length) return false
      return selectedTools.some(
        (selectedTool) =>
          (selectedTool.provider_name === payload.name ||
            matchesProviderReference(payload, selectedTool.provider_name)) &&
          selectedTool.tool_name === tool.name,
      )
    },
    [payload, selectedTools],
  )

  const totalToolsNum = actions.length
  const selectedToolsNum = actions.filter((action) => getIsDisabled(action)).length
  const isAllSelected = selectedToolsNum === totalToolsNum

  if (previousHasSearchText !== hasSearchText) {
    setPreviousHasSearchText(hasSearchText)
    setOpen(hasSearchText)
  }

  const groupName = useMemo(() => {
    if (payload.type === CollectionType.builtIn) return payload.author

    if (payload.type === CollectionType.custom)
      return t(($) => $['tabs.customTool'], { ns: 'workflow' })

    if (payload.type === CollectionType.workflow)
      return t(($) => $['tabs.workflowTool'], { ns: 'workflow' })

    return ''
  }, [payload.author, payload.type, t])

  const providerDetails = (
    <div
      className={cn(
        'flex h-8 min-w-0 grow items-center',
        (isShowCanNotChooseMCPTip || isPlanDisabled) && 'opacity-30',
      )}
    >
      <BlockIcon
        className="shrink-0"
        type={BlockEnum.Tool}
        toolIcon={normalizedIcon}
        toolIconDark={normalizedIconDark}
        toolProviderType={payload.type}
      />
      <div className="ms-2 flex w-0 grow items-center text-sm text-text-primary">
        <span className="max-w-62.5 truncate">
          {notShowProvider ? actions[0]?.label[language] : payload.label[language]}
        </span>
        {isFlatView && groupName && (
          <span className="ms-2 shrink-0 system-xs-regular text-text-quaternary">{groupName}</span>
        )}
        {isMCPTool && (
          <span
            aria-hidden
            className="ms-2 i-custom-vender-other-mcp size-3.5 shrink-0 text-text-quaternary"
          />
        )}
      </div>
    </div>
  )

  const selectedStatus = selectedToolsNum
    ? isAllSelected
      ? t(($) => $['tabs.allAdded'], { ns: 'workflow' })
      : `${selectedToolsNum} / ${totalToolsNum}`
    : undefined

  const handleSelectAll = () => {
    onSelectMultiple?.(
      BlockEnum.Tool,
      actions
        .filter((action) => !getIsDisabled(action))
        .map((tool) => {
          const params: Record<string, string> = {}
          tool.parameters?.forEach((item) => {
            params[item.name] = ''
          })
          return {
            provider_id: getProviderReference(payload),
            provider_type: payload.type,
            provider_name: payload.name,
            provider_show_name: payload.label[language],
            plugin_id: payload.plugin_id!,
            plugin_unique_identifier: payload.plugin_unique_identifier!,
            provider_icon: normalizedIcon,
            provider_icon_dark: normalizedIconDark,
            tool_name: tool.name,
            tool_label: tool.label[language]!,
            tool_description: tool.description[language],
            title: tool.label[language]!,
            is_team_authorization: payload.is_team_authorization,
            paramSchemas: tool.parameters,
            params,
          }
        }),
    )
  }

  const handleWorkflowToolSelect = () => {
    const tool = actions[0]!
    const params: Record<string, string> = {}
    tool.parameters?.forEach((item) => {
      params[item.name] = ''
    })
    onSelect(BlockEnum.Tool, {
      provider_id: getProviderReference(payload),
      provider_type: payload.type,
      provider_name: payload.name,
      provider_show_name: payload.label[language],
      plugin_id: payload.plugin_id,
      plugin_unique_identifier: payload.plugin_unique_identifier,
      provider_icon: normalizedIcon,
      provider_icon_dark: normalizedIconDark,
      tool_name: tool.name,
      tool_label: tool.label[language]!,
      tool_description: tool.description[language],
      title: tool.label[language]!,
      is_team_authorization: payload.is_team_authorization,
      paramSchemas: tool.parameters,
      params,
    })
  }

  if (notShowProvider) {
    const rowContent = (
      <>
        {providerDetails}
        {!canNotSelectMultiple && selectedStatus && (
          <span className="ms-2 shrink-0 system-xs-regular text-text-tertiary">
            {t(($) => $['addToolModal.added'], { ns: 'tools' })}
          </span>
        )}
      </>
    )
    return (
      <div className={cn('mb-1 last-of-type:mb-0', className)}>
        {isPlanDisabled ? (
          <LockedWorkflowToolOption>{rowContent}</LockedWorkflowToolOption>
        ) : (
          <BlockSelectorRow onClick={handleWorkflowToolSelect}>{rowContent}</BlockSelectorRow>
        )}
      </div>
    )
  }

  return (
    <Collapsible
      className={cn('mb-1 last-of-type:mb-0', className)}
      open={open}
      onOpenChange={setOpen}
    >
      <div className="group/item relative flex w-full items-center rounded-lg">
        <CollapsibleTrigger
          aria-controls={panelId}
          className="group/collapsible flex h-8 min-h-8 w-full min-w-0 touch-manipulation items-center justify-start gap-0 rounded-lg bg-transparent ps-3 pe-2 text-start system-sm-medium text-text-secondary select-none group-hover/item:bg-state-base-hover hover:bg-state-base-hover hover:text-text-primary focus-visible:-outline-offset-2 data-panel-open:text-text-primary"
        >
          {providerDetails}
          {!isShowCanNotChooseMCPTip && !canNotSelectMultiple && selectedStatus && (
            <span
              className={cn(
                'ms-2 shrink-0 system-xs-regular text-text-tertiary',
                !isAllSelected &&
                  'group-focus-within/item:hidden group-hover/item:hidden [@media(hover:none)]:hidden',
              )}
            >
              {selectedStatus}
            </span>
          )}
          <span
            aria-hidden
            className={cn(
              'ms-2 i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary transition-transform group-data-panel-open/collapsible:rotate-90 motion-reduce:transition-none',
              !isShowCanNotChooseMCPTip &&
                !canNotSelectMultiple &&
                !isAllSelected &&
                onSelectMultiple &&
                'group-focus-within/item:hidden group-hover/item:hidden [@media(hover:none)]:hidden',
              isShowCanNotChooseMCPTip && 'me-7',
            )}
          />
        </CollapsibleTrigger>

        {!isShowCanNotChooseMCPTip &&
          !canNotSelectMultiple &&
          !isAllSelected &&
          onSelectMultiple && (
            <Button
              variant="ghost"
              size="sm"
              className="pointer-events-none absolute inset-e-1 top-1/2 -translate-y-1/2 text-components-button-secondary-accent-text opacity-0 group-focus-within/item:pointer-events-auto group-focus-within/item:opacity-100 group-hover/item:pointer-events-auto group-hover/item:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100"
              onClick={(event) => {
                event.stopPropagation()
                handleSelectAll()
              }}
            >
              {t(($) => $['tabs.addAll'], { ns: 'workflow' })}
            </Button>
          )}
        {isShowCanNotChooseMCPTip && (
          <div className="absolute inset-e-3 top-1/2 flex -translate-y-1/2">
            <McpToolNotSupportTooltip />
          </div>
        )}
      </div>

      <CollapsiblePanel id={panelId}>
        {actions.map((action) => (
          <ActionItem
            key={action.name}
            provider={payload}
            payload={action}
            previewCardHandle={previewCardHandle}
            onSelect={onSelect}
            disabled={getIsDisabled(action) || isShowCanNotChooseMCPTip}
            isAdded={getIsDisabled(action)}
          />
        ))}
      </CollapsiblePanel>
    </Collapsible>
  )
}
export default memo(Tool)
