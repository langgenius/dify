import type { PopoverActions } from '@langgenius/dify-ui/popover'
import type { ReactNode } from 'react'
import type { ChecklistItem } from '../../hooks/use-checklist'
import type { CommonEdgeType } from '../../types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Popover,
  PopoverClose,
  PopoverContent,
  PopoverDescription,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { memo, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { useEdges } from 'reactflow'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { useChecklist } from '../../hooks/use-checklist'
import { useNodesInteractions } from '../../hooks/use-nodes-interactions'
import { useStore } from '../../store/workflow'
import { ChecklistNodeGroup } from './node-group'
import { ChecklistPluginGroup } from './plugin-group'

export type WorkflowChecklistProps = {
  disabled: boolean
  showGoTo?: boolean
  onItemClick?: (item: ChecklistItem) => void
}

export const ChecklistView = ({
  disabled,
  showGoTo = true,
  onItemClick,
  items: needWarningNodes,
  renderActions,
}: WorkflowChecklistProps & {
  items: ChecklistItem[]
  renderActions?: (close: () => void) => ReactNode
}) => {
  const { t } = useTranslation(['common', 'workflow'])
  const popoverActionsRef = useRef<PopoverActions>(null)
  const { handleNodeSelect } = useNodesInteractions()
  const setOpenInlineAgentPanelNodeId = useStore((state) => state.setOpenInlineAgentPanelNodeId)
  const checklistLabel = t(($) => $['panel.checklist'], { ns: 'workflow' })
  const { pluginItems, nodeItems } = useMemo(() => {
    const plugins: ChecklistItem[] = []
    const regular: ChecklistItem[] = []
    for (const item of needWarningNodes) {
      if (item.isPluginMissing) plugins.push(item)
      else regular.push(item)
    }
    return { pluginItems: plugins, nodeItems: regular }
  }, [needWarningNodes])
  const handleItemClick = (item: ChecklistItem) => {
    if (onItemClick) onItemClick(item)
    else {
      handleNodeSelect(item.id)
      if (item.openInlineAgentPanel) setOpenInlineAgentPanelNodeId(item.id)
    }
  }

  return (
    <Popover actionsRef={popoverActionsRef}>
      <Tooltip>
        <TooltipTrigger
          render={
            <PopoverTrigger
              disabled={disabled}
              render={
                <button
                  type="button"
                  className={cn(
                    'group relative ms-0.5 flex size-7 items-center justify-center rounded-md border-none bg-transparent p-0',
                    'data-disabled:cursor-not-allowed data-disabled:opacity-50',
                  )}
                  disabled={disabled || undefined}
                >
                  <span className="sr-only">{checklistLabel}</span>
                  <span className="flex size-full items-center justify-center rounded-md group-data-popup-open:bg-state-accent-hover hover:bg-state-accent-hover">
                    <span
                      className="i-ri-list-check-3 size-4 text-components-button-ghost-text group-hover:text-components-button-secondary-accent-text group-data-popup-open:text-components-button-secondary-accent-text"
                      aria-hidden="true"
                    />
                  </span>
                  {!!needWarningNodes.length && (
                    <span className="absolute -inset-e-1.5 -top-1.5 flex h-4.5 min-w-4.5 items-center justify-center rounded-full border border-gray-100 bg-text-warning-secondary text-[11px] font-semibold text-white">
                      {needWarningNodes.length}
                    </span>
                  )}
                </button>
              }
            />
          }
        />
        <TooltipContent>{checklistLabel}</TooltipContent>
      </Tooltip>
      <PopoverContent
        align="start"
        sideOffset={12}
        alignOffset={-30}
        className="w-105 rounded-2xl bg-background-default-subtle"
      >
        <div className="overflow-y-auto" style={{ maxHeight: 'calc(2 / 3 * 100vh)' }}>
          <div className="flex flex-col gap-0.5 px-3 pt-3.5 pb-1">
            <div className="flex items-start px-1">
              <div className="min-w-0 grow pe-8">
                <PopoverTitle className="text-base/6 font-semibold text-text-primary">
                  {checklistLabel}
                  {needWarningNodes.length > 0 && `(${needWarningNodes.length})`}
                </PopoverTitle>
              </div>
              <PopoverClose
                render={
                  <IconButton
                    size="lg"
                    aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                    className="-me-1 -mt-1 shrink-0"
                  >
                    <span className="i-ri-close-line size-4" aria-hidden="true" />
                  </IconButton>
                }
              />
            </div>
            {needWarningNodes.length > 0 && (
              <PopoverDescription className="px-1 text-xs/4 text-text-tertiary">
                {t(($) => $['panel.checklistDescription'], { ns: 'workflow' })}
              </PopoverDescription>
            )}
          </div>

          {needWarningNodes.length > 0 ? (
            <div className="flex flex-col gap-1 px-4 pt-1 pb-4">
              {pluginItems.length > 0 && <ChecklistPluginGroup items={pluginItems} />}
              {nodeItems.map((item) => (
                <ChecklistNodeGroup
                  key={item.id}
                  item={item}
                  showGoTo={showGoTo}
                  onItemClick={handleItemClick}
                />
              ))}
              {renderActions?.(() => popoverActionsRef.current?.close())}
            </div>
          ) : (
            <div className="mx-4 mb-3 rounded-lg py-4 text-center text-xs text-text-tertiary">
              <span className="mx-auto mb-1.25 i-custom-vender-line-general-checklist-square block h-8 w-8 text-text-quaternary" />
              {t(($) => $['panel.checklistResolved'], { ns: 'workflow' })}
            </div>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

const WorkflowChecklist = (props: WorkflowChecklistProps) => {
  const edges = useEdges<CommonEdgeType>()
  const nodes = useNodes()
  const items = useChecklist(nodes, edges)
  return <ChecklistView {...props} items={items} />
}

export default memo(WorkflowChecklist)
