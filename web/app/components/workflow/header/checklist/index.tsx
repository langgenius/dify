import type { ReactNode } from 'react'
import type { ChecklistItem } from '../../hooks/use-checklist'
import type { Node } from '../../types'
import { Button } from '@langgenius/dify-ui/button'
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
import { useQueries, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { isTestCredentialMethodEnabled } from '@/app/components/plugins/plugin-auth/app-user-auth/draft'
import { AuthCategory } from '@/app/components/plugins/plugin-auth/types'
import useNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { consoleQuery } from '@/service/console'
import { pluginCredentialInfoQueryOptions } from '@/service/plugin-credential-queries'
import { editorResourceKindAtom } from '../../editor-resource/state'
import {
  useCallAgentChecklist,
  useRefreshOnAgentBindingChange,
  withCallAgentFindings,
} from '../../hooks/use-call-agent-checklist'
import { hasWorkflowError, useChecklist, useWorkflowConnections } from '../../hooks/use-checklist'
import { useNodesInteractions } from '../../hooks/use-nodes-interactions'
import { useStore } from '../../store/workflow'
import { getWorkflowPathDepthIssue } from '../../utils/workflow'
import { ChecklistNodeGroup } from './node-group'
import { ChecklistPluginGroup } from './plugin-group'

export type WorkflowChecklistProps = {
  disabled: boolean
  showGoTo?: boolean
  onItemClick?: (item: ChecklistItem) => void
}

function useMissingTestConnections(
  connections: ReturnType<typeof useChecklist>['testConnections'],
  enabled: boolean,
) {
  const providers = useMemo(() => {
    const names = new Set<string>()
    if (enabled) {
      for (const { provider, draft } of connections.values()) {
        if (provider && draft.testCredentialId) names.add(provider)
      }
    }
    return [...names]
  }, [connections, enabled])

  return useQueries({
    // Match the test run picker: only connections available to the current member can be used.
    queries: providers.map((provider) =>
      pluginCredentialInfoQueryOptions(
        { category: AuthCategory.tool, provider },
        { enabled: true, includeCredentialIds: [] },
      ),
    ),
    combine: (results) => {
      if (!enabled) return []
      const byProvider = new Map(providers.map((provider, index) => [provider, results[index]]))
      const missing: string[] = []
      for (const [id, { provider, draft }] of connections) {
        if (!draft.testCredentialId) {
          missing.push(id)
          continue
        }
        const result = provider && byProvider.get(provider)
        if (!result || !result.isSuccess) continue
        const selected = result.data.credentials.find((item) => item.id === draft.testCredentialId)
        if (!selected || !isTestCredentialMethodEnabled(selected, draft)) missing.push(id)
      }
      return missing
    },
  })
}

export const ChecklistView = ({
  disabled,
  showGoTo = true,
  onItemClick,
  displayItems: localItems,
  testConnections,
  maxDepth,
  renderActions,
  nodes,
}: WorkflowChecklistProps &
  ReturnType<typeof useChecklist> & {
    nodes: Node[]
    renderActions?: (close: () => void) => ReactNode
  }) => {
  const { t } = useTranslation(['common', 'workflow', 'workflowAgent', 'agentV2'])
  // Only merge publication issues for display. Builder fixes and test runs use local errors.
  useRefreshOnAgentBindingChange()
  const agentCheck = useCallAgentChecklist(nodes)
  const displayItems = withCallAgentFindings(localItems, nodes, agentCheck.findings)
  const triggerId = useId()
  const open = useStore((state) => state.checklistOpen)
  const setOpen = useStore((state) => state.setChecklistOpen)
  const isApp = useAtomValue(editorResourceKindAtom) === 'app'
  const { data: features } = useQuery(consoleQuery.features.get.queryOptions({ enabled: isApp }))
  const depthIssue = isApp
    ? getWorkflowPathDepthIssue(maxDepth, features?.workflow_max_tree_depth)
    : undefined
  const missingIds = useMissingTestConnections(
    testConnections,
    isApp && !!features?.end_user_auth_enabled,
  )
  const showTestConnections = missingIds.length > 0
  const { handleNodeSelect } = useNodesInteractions()
  const setPendingNodePanelFocusId = useStore((state) => state.setPendingNodePanelFocusId)
  const setOpenInlineAgentPanelNodeId = useStore((state) => state.setOpenInlineAgentPanelNodeId)
  const checklistLabel = t(($) => $['panel.checklist'], { ns: 'workflow' })
  const { pluginItems, nodeItems } = useMemo(() => {
    const plugins: ChecklistItem[] = []
    const regular: ChecklistItem[] = []
    const missing = new Set(missingIds)
    const message = showTestConnections
      ? t(($) => $['errorMsg.configureTestRunConnection'], { ns: 'workflow' })
      : undefined
    for (const item of displayItems) {
      if (item.isPluginMissing) plugins.push(item)
      else if (message && missing.has(item.id))
        regular.push({
          ...item,
          missingTestConnection: true,
          errorMessages: [...item.errorMessages, message],
        })
      else if (hasWorkflowError(item)) regular.push(item)
    }
    return { pluginItems: plugins, nodeItems: regular }
  }, [displayItems, missingIds, showTestConnections, t])
  const checkingAgents = agentCheck.status === 'checking'
  const incomplete = agentCheck.status === 'incomplete'
  const issueCount =
    pluginItems.length + nodeItems.length + (depthIssue ? 1 : 0) + (incomplete ? 1 : 0)
  const handleItemClick = (item: ChecklistItem) => {
    if (onItemClick) onItemClick(item)
    else {
      handleNodeSelect(item.id)
      if (item.missingTestConnection) setPendingNodePanelFocusId(item.id)
      if (item.openInlineAgentPanel) setOpenInlineAgentPanelNodeId(item.id)
    }
  }

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        if (next && agentCheck.status === 'valid') void agentCheck.recheck()
      }}
      triggerId={triggerId}
    >
      <Tooltip>
        <TooltipTrigger
          render={
            <PopoverTrigger
              id={triggerId}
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
                  {issueCount > 0 && (
                    <span className="absolute -inset-e-1.5 -top-1.5 flex h-4.5 min-w-4.5 items-center justify-center rounded-full border border-gray-100 bg-text-warning-secondary text-[11px] font-semibold text-white">
                      {issueCount}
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
        className="w-105 max-w-(--available-width) rounded-2xl bg-background-default-subtle"
      >
        <div className="overflow-y-auto" style={{ maxHeight: 'calc(2 / 3 * 100vh)' }}>
          <div className="flex flex-col gap-0.5 px-3 pt-3.5 pb-1">
            <div className="flex items-start px-1">
              <div className="min-w-0 grow pe-8">
                <PopoverTitle className="text-base/6 font-semibold text-text-primary">
                  {checklistLabel}
                  {issueCount > 0 && `(${issueCount})`}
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
            {issueCount > 0 && !showTestConnections && (
              <PopoverDescription className="px-1 text-xs/4 text-text-tertiary">
                {t(($) => $['panel.checklistDescription'], { ns: 'workflow' })}
              </PopoverDescription>
            )}
          </div>

          {issueCount > 0 || checkingAgents ? (
            <div className="flex flex-col gap-1 px-4 pt-1 pb-4">
              {agentCheck.status !== 'valid' && (
                <div className="flex items-center justify-between gap-2 px-2 py-1 text-xs text-text-secondary">
                  <span role="status">
                    {checkingAgents
                      ? t(($) => $.loading, { ns: 'common' })
                      : incomplete
                        ? t(($) => $['nodes.agent.checklist.incomplete'], { ns: 'workflowAgent' })
                        : t(($) => $['agentDetail.configure.callAgents.title'], { ns: 'agentV2' })}
                  </span>
                  {!checkingAgents && (
                    <Button size="sm" onClick={() => void agentCheck.recheck()}>
                      {t(($) => $['operation.retry'], { ns: 'common' })}
                    </Button>
                  )}
                </div>
              )}
              {depthIssue && (
                <div className="rounded-[10px] bg-components-panel-on-panel-item-bg p-2">
                  <p className="text-sm/5 font-medium text-text-primary">
                    {t(($) => $['panel.longestPath'], {
                      ns: 'workflow',
                      depth: Number.isFinite(depthIssue.depth) ? depthIssue.depth : '∞',
                      limit: depthIssue.limit,
                    })}
                  </p>
                  <p className="mt-1 text-xs/4 text-text-warning">
                    {t(($) => $['panel.longestPathOverLimit'], {
                      ns: 'workflow',
                      limit: depthIssue.limit,
                    })}
                  </p>
                </div>
              )}
              {pluginItems.length > 0 && <ChecklistPluginGroup items={pluginItems} />}
              {nodeItems.map((item) => (
                <ChecklistNodeGroup
                  key={item.id}
                  item={item}
                  showGoTo={showGoTo}
                  onItemClick={handleItemClick}
                />
              ))}
              {renderActions?.(() => setOpen(false))}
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
  const nodes = useNodes()
  const connections = useWorkflowConnections()
  const checklist = useChecklist(nodes, connections)
  return <ChecklistView {...props} {...checklist} nodes={nodes} />
}

export default memo(WorkflowChecklist)
