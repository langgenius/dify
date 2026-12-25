import type { ReactNode } from 'react'
import type { Node } from 'reactflow'
import type { ToolValue } from '@/app/components/workflow/block-selector/types'
import type { NodeOutPutVar } from '@/app/components/workflow/types'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Separator } from '@langgenius/dify-ui/separator'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useQuery } from '@tanstack/react-query'
import { useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import ToolSelector from '@/app/components/plugins/plugin-detail-panel/tool-selector'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { useMCPToolAvailability } from '@/app/components/workflow/nodes/_base/components/use-mcp-tool-availability'
import { consoleQuery } from '@/service/console'

type Props = {
  disabled?: boolean
  value: ToolValue[]
  label: string
  required?: boolean
  tooltip?: ReactNode
  supportCollapse?: boolean
  scope?: string
  onChange: (value: ToolValue[]) => void
  nodeOutputVars: NodeOutPutVar[]
  availableNodes: Node[]
  nodeId?: string
}

const getToolKey = (tool: ToolValue) => `${tool.provider_name}:${tool.tool_name}`

const MultipleToolSelector = ({
  disabled,
  value = [],
  label,
  required,
  tooltip,
  supportCollapse,
  scope,
  onChange,
  nodeOutputVars,
  availableNodes,
  nodeId,
}: Props) => {
  const titleId = useId()

  const { t } = useTranslation(['appDebug', 'plugin'])
  const { allowed: isMCPToolAllowed } = useMCPToolAvailability()
  const { data: mcpTools } = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({ select: selectToolsWithProvider }),
  )
  const addToolButtonRef = useRef<HTMLButtonElement>(null)
  const toolItemTriggerByKeyRef = useRefWithInit(() => new Map<string, HTMLButtonElement>())
  const pendingFocusTargetRef = useRef<{
    toolKey?: string
    previousValue: ToolValue[]
  } | null>(null)
  const enabledCount = value.filter((item) => {
    const isMCPTool = mcpTools?.find((tool) => tool.id === item.provider_name)
    if (isMCPTool) return item.enabled && isMCPToolAllowed
    return item.enabled
  }).length
  const [toolsOpen, setToolsOpen] = useState(true)

  useLayoutEffect(() => {
    const pendingFocusTarget = pendingFocusTargetRef.current
    if (!pendingFocusTarget || pendingFocusTarget.previousValue === value) return

    const focusTarget = pendingFocusTarget.toolKey
      ? toolItemTriggerByKeyRef.current.get(pendingFocusTarget.toolKey)
      : addToolButtonRef.current
    const resolvedFocusTarget = focusTarget ?? addToolButtonRef.current

    resolvedFocusTarget?.focus()
    pendingFocusTargetRef.current = null
  }, [value, toolItemTriggerByKeyRef])

  // add tool
  const [selectorOpen, setSelectorOpen] = useState(false)
  const [panelShowState, setPanelShowState] = useState(true)
  const handleAdd = (val: ToolValue) => {
    const newValue = [...value, val]
    // deduplication
    const deduplication = newValue.reduce((acc, cur) => {
      if (
        !acc.find(
          (item) => item.provider_name === cur.provider_name && item.tool_name === cur.tool_name,
        )
      )
        acc.push(cur)
      return acc
    }, [] as ToolValue[])
    // update value
    onChange(deduplication)
    setSelectorOpen(false)
  }

  const handleAddMultiple = (val: ToolValue[]) => {
    const newValue = [...value, ...val]
    // deduplication
    const deduplication = newValue.reduce((acc, cur) => {
      if (
        !acc.find(
          (item) => item.provider_name === cur.provider_name && item.tool_name === cur.tool_name,
        )
      )
        acc.push(cur)
      return acc
    }, [] as ToolValue[])
    // update value
    onChange(deduplication)
    setSelectorOpen(false)
  }

  // delete tool
  const handleDelete = (index: number) => {
    const newValue = [...value]
    newValue.splice(index, 1)
    const nextFocusTool = value[index + 1] ?? value[index - 1]
    pendingFocusTargetRef.current = {
      toolKey: nextFocusTool ? getToolKey(nextFocusTool) : undefined,
      previousValue: value,
    }
    onChange(newValue)
  }

  // configure tool
  const handleConfigure = (val: ToolValue, index: number) => {
    const newValue = [...value]
    newValue[index] = val
    onChange(newValue)
  }

  return (
    <Collapsible open={supportCollapse ? toolsOpen : true} onOpenChange={setToolsOpen}>
      <div className="mb-1 flex items-center">
        <div className="flex grow items-center gap-0.5">
          {supportCollapse ? (
            <CollapsibleTrigger
              aria-label={label}
              className="group/collapse flex h-6 min-h-0 min-w-0 touch-manipulation items-center justify-start gap-0.5 rounded-lg bg-transparent system-sm-medium text-text-secondary select-none hover:text-text-primary data-panel-open:text-text-primary"
            >
              <span
                id={titleId}
                className="truncate system-sm-semibold-uppercase text-text-secondary"
              >
                {label}
              </span>
              {required && <span className="text-red-500">*</span>}
              <span
                aria-hidden
                className="i-custom-vender-solid-general-arrow-down-round-fill size-4 shrink-0 -rotate-90 text-text-quaternary transition-transform group-hover/collapse:text-text-secondary group-data-panel-open/collapse:rotate-0 motion-reduce:transition-none"
              />
            </CollapsibleTrigger>
          ) : (
            <>
              <div
                id={titleId}
                className="flex h-6 min-w-0 items-center truncate system-sm-semibold-uppercase text-text-secondary"
              >
                {label}
              </div>
              {required && <div className="text-red-500">*</div>}
            </>
          )}
          {tooltip ? (
            <Infotip>
              <InfotipTrigger aria-labelledby={titleId} />
              <InfotipContent aria-labelledby={titleId}>{tooltip}</InfotipContent>
            </Infotip>
          ) : null}
        </div>
        {value.length > 0 && (
          <>
            <div className="flex items-center gap-1 system-xs-medium text-text-tertiary">
              <span>{`${enabledCount}/${value.length}`}</span>
              <span>{t(($) => $['agent.tools.enabled'], { ns: 'appDebug' })}</span>
            </div>
            <Separator decorative orientation="vertical" className="ms-3 me-1 h-3" />
          </>
        )}
        {!disabled && (
          <ToolSelector
            nodeId={nodeId}
            nodeOutputVars={nodeOutputVars}
            availableNodes={availableNodes}
            scope={scope}
            value={undefined}
            selectedTools={value}
            onSelect={handleAdd}
            controlledState={selectorOpen}
            onControlledStateChange={setSelectorOpen}
            trigger={
              <IconButton
                ref={addToolButtonRef}
                variant="ghost"
                size="md"
                aria-label={t(($) => $['detailPanel.toolSelector.title'], { ns: 'plugin' })}
                className="mx-1"
                onClick={() => {
                  setToolsOpen(true)
                  setPanelShowState(true)
                }}
              >
                <span className="i-ri-add-line size-4" aria-hidden />
              </IconButton>
            }
            panelShowState={panelShowState}
            onPanelShowStateChange={setPanelShowState}
            isEdit={false}
            onSelectMultiple={handleAddMultiple}
          />
        )}
      </div>
      <CollapsiblePanel>
        {value.length === 0 && (
          <div className="flex justify-center rounded-[10px] bg-background-section p-3 system-xs-regular text-text-tertiary">
            {t(($) => $['detailPanel.toolSelector.empty'], { ns: 'plugin' })}
          </div>
        )}
        {value.length > 0 &&
          value.map((item, index) => {
            const toolKey = getToolKey(item)

            return (
              <div className="mb-1" key={toolKey}>
                <ToolSelector
                  nodeId={nodeId}
                  nodeOutputVars={nodeOutputVars}
                  availableNodes={availableNodes}
                  scope={scope}
                  value={item}
                  selectedTools={value}
                  onSelect={(item) => handleConfigure(item, index)}
                  onSelectMultiple={handleAddMultiple}
                  onDelete={() => handleDelete(index)}
                  triggerRef={(element) => {
                    if (element) toolItemTriggerByKeyRef.current.set(toolKey, element)
                    else toolItemTriggerByKeyRef.current.delete(toolKey)
                  }}
                  supportEnableSwitch
                  isEdit
                />
              </div>
            )
          })}
      </CollapsiblePanel>
    </Collapsible>
  )
}

export default MultipleToolSelector
