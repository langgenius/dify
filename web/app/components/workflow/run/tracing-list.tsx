'use client'
import type { MouseEvent } from 'react'
import type { ExternalTraceRun } from './external-trace-row'
import type { AgentLogItemWithChildren, NodeTracing } from '@/types/workflow'
import { cn } from '@langgenius/dify-ui/cn'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getHoveredParallelId } from './get-hovered-parallel-id'
import { useCollapsedNodes } from './hooks'
import NodePanel from './node'
import formatNodeList from './utils/format-log'

type TracingListProps = {
  list: NodeTracing[]
  treeNodes?: NodeTracing[]
  externalTraceRun?: ExternalTraceRun
  hideNodeInfo?: boolean
  hideNodeProcessDetail?: boolean
  collapsedNodes?: ReadonlySet<string>
  onToggleCollapse?: (id: string) => void
  onShowIterationDetail?: (nodeId: string) => void
  onShowLoopDetail?: (nodeId: string) => void
  onShowRetryDetail?: (detail: NodeTracing[]) => void
  onShowToolCalls?: (nodeId: string) => void
  onShowAgentOrToolLog?: (detail?: AgentLogItemWithChildren) => void
}

const TracingList = ({
  list,
  treeNodes,
  externalTraceRun,
  hideNodeInfo = false,
  hideNodeProcessDetail = false,
  collapsedNodes,
  onToggleCollapse,
  onShowIterationDetail,
  onShowLoopDetail,
  onShowRetryDetail,
  onShowToolCalls,
  onShowAgentOrToolLog,
}: TracingListProps) => {
  const { t } = useTranslation(['workflow'])
  const resolvedTreeNodes = treeNodes ?? formatNodeList(list, t)
  const { collapsedNodes: activeCollapsedNodes, toggleCollapse } = useCollapsedNodes(
    collapsedNodes,
    onToggleCollapse,
  )
  const [hoveredParallel, setHoveredParallel] = useState<string | null>(null)

  const handleParallelMouseEnter = useCallback((id: string) => {
    setHoveredParallel(id)
  }, [])

  const handleParallelMouseLeave = useCallback((e: MouseEvent) => {
    setHoveredParallel(getHoveredParallelId(e.relatedTarget))
  }, [])

  const renderNode = (node: NodeTracing) => {
    const isParallelFirstNode = !!node.parallelDetail?.isParallelStartNode
    if (isParallelFirstNode) {
      const parallelDetail = node.parallelDetail!
      const isCollapsed = activeCollapsedNodes.has(node.id)
      const isHovered = hoveredParallel === node.id
      return (
        <div
          key={node.id}
          className="relative ms-4 mb-2"
          data-parallel-id={node.id}
          onMouseEnter={() => handleParallelMouseEnter(node.id)}
          onMouseLeave={handleParallelMouseLeave}
        >
          <div className="mb-1 flex items-center">
            <button
              type="button"
              aria-controls={`${node.id}-children`}
              aria-expanded={!isCollapsed}
              aria-label={parallelDetail.parallelTitle}
              onClick={() => toggleCollapse(node.id)}
              className={cn(
                'me-2 transition-colors',
                isHovered
                  ? 'rounded-sm border-components-button-primary-border bg-components-button-primary-bg text-text-primary-on-surface'
                  : 'text-text-secondary hover:text-text-primary',
              )}
            >
              {isHovered ? (
                <span aria-hidden className="i-ri-arrow-down-s-line size-3" />
              ) : (
                <span aria-hidden className="i-ri-menu-4-line size-3 text-text-tertiary" />
              )}
            </button>
            <div className="flex items-center system-xs-semibold-uppercase text-text-secondary">
              <span>{parallelDetail.parallelTitle}</span>
            </div>
            <div
              className="mx-2 h-px grow bg-divider-subtle"
              style={{
                background:
                  'linear-gradient(to right, rgba(16, 24, 40, 0.08), rgba(255, 255, 255, 0)',
              }}
            ></div>
          </div>
          <div id={`${node.id}-children`} hidden={isCollapsed} className="relative ps-2">
            <div
              className={cn(
                'absolute inset-s-1.25 top-0 bottom-0 w-0.5',
                isHovered ? 'bg-text-accent-secondary' : 'bg-divider-subtle',
              )}
            ></div>
            {parallelDetail.children!.map(renderNode)}
          </div>
        </div>
      )
    }
    const isHovered = hoveredParallel === node.id
    return (
      <div key={node.id}>
        <div
          className={cn(
            '-mb-1.5 ps-4 system-2xs-medium-uppercase',
            isHovered ? 'text-text-tertiary' : 'text-text-quaternary',
          )}
        >
          {node?.parallelDetail?.branchTitle}
        </div>
        <NodePanel
          nodeInfo={node}
          allExecutions={list}
          externalTraceRun={externalTraceRun}
          onShowIterationDetail={
            onShowIterationDetail ? () => onShowIterationDetail(node.id) : undefined
          }
          onShowLoopDetail={onShowLoopDetail ? () => onShowLoopDetail(node.id) : undefined}
          onShowRetryDetail={onShowRetryDetail}
          onShowToolCalls={onShowToolCalls ? () => onShowToolCalls(node.id) : undefined}
          onShowAgentOrToolLog={onShowAgentOrToolLog}
          hideInfo={hideNodeInfo}
          hideProcessDetail={hideNodeProcessDetail}
        />
      </div>
    )
  }

  return <>{resolvedTreeNodes.map(renderNode)}</>
}

export default TracingList
