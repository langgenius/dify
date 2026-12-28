import type { ExternalTraceRun } from './external-trace-row'
import type { WorkflowLogRun } from './subagent-calls/context'
import type { WorkflowRunInfo } from './workflow-tool-tracing-context'
import type { NodeTracing } from '@/types/workflow'
import { cn } from '@langgenius/dify-ui/cn'
import { use, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { BlockEnum } from '../types'
import { AgentInputTruncationContext } from './agent-input-truncation-context'
import { useCollapsedNodes, useLogs } from './hooks'
import SpecialResultPanel from './special-result-panel'
import { WorkflowSubagentCallsContext } from './subagent-calls/context'
import { WorkflowSubagentCallsProvider } from './subagent-calls/provider'
import { ToolCallsPanel } from './tool-calls/tool-calls-panel'
import TracingList from './tracing-list'
import formatNodeList from './utils/format-log'
import { getIterationDurationMap, getIterationResultList } from './utils/format-log/iteration'
import WorkflowToolTracing from './workflow-tool-tracing'
import { WorkflowToolTracingContext } from './workflow-tool-tracing-context'

export type TracingPanelProps = {
  list: NodeTracing[]
  externalTraceRun?: ExternalTraceRun
  workflowLogRun?: WorkflowLogRun
  workflowDraftAppId?: string
  previewTracing?: NodeTracing[]
  className?: string
  hideNodeInfo?: boolean
  hideNodeProcessDetail?: boolean
  totalElapsedTime?: number
  workflowRun?: WorkflowRunInfo
}

function findExecution(nodes: NodeTracing[], id: string): NodeTracing | undefined {
  for (const node of nodes) {
    if (node.id === id) return node
    const child = node.parallelDetail?.children && findExecution(node.parallelDetail.children, id)
    if (child) return child
  }
}

const TracingPanel = ({
  list,
  externalTraceRun,
  workflowLogRun,
  workflowDraftAppId,
  previewTracing,
  className,
  hideNodeInfo = false,
  hideNodeProcessDetail = false,
  totalElapsedTime,
  workflowRun,
}: TracingPanelProps) => {
  // Debugger turns are excluded from published logs. Use only the selected message's
  // snapshots, keyed by execution (one canvas node may run many times).
  const previewExecutions =
    previewTracing &&
    new Map(
      previewTracing
        .filter((node) => node.subagentCalls?.length)
        .map((node) => [node.node_execution_id ?? node.id, node]),
    )
  const parentTracing = use(WorkflowToolTracingContext)
  const resolveParentNodeTitle = use(AgentInputTruncationContext)
  const resolveNodeTitle = useMemo(() => {
    if (!resolveParentNodeTitle) return undefined
    const titles = new Map<string, string>()
    for (const { node_id, title } of list) {
      if (title) titles.set(node_id, title)
    }
    return (nodeId: string) => titles.get(nodeId) ?? resolveParentNodeTitle(nodeId)
  }, [list, resolveParentNodeTitle])
  const currentWorkflowRun = workflowRun ?? parentTracing?.workflowRun
  const [workflowTool, setWorkflowTool] = useState<NodeTracing | null>(null)
  const { t } = useTranslation(['workflow'])
  const treeNodes = formatNodeList(list, t)
  const [containerId, setContainerId] = useState<string | null>(null)
  const container = containerId ? findExecution(treeNodes, containerId) : undefined
  const iteration = container?.node_type === BlockEnum.Iteration ? container : undefined
  const loop = container?.node_type === BlockEnum.Loop ? container : undefined
  const toolCallsNode = container && !iteration && !loop ? container : undefined
  // Keep parallel collapse state above TracingList so it survives unmounting during detail navigation.
  const { collapsedNodes, toggleCollapse } = useCollapsedNodes()

  const logs = useLogs()

  const content =
    workflowTool && currentWorkflowRun ? (
      <WorkflowSubagentCallsContext value={null}>
        <WorkflowToolTracing
          key={workflowTool.id}
          node={workflowTool}
          workflowRun={currentWorkflowRun}
          onBack={() => setWorkflowTool(null)}
          renderTracingPanel={renderTracingPanel}
        />
      </WorkflowSubagentCallsContext>
    ) : toolCallsNode ? (
      <ToolCallsPanel nodeInfo={toolCallsNode} onBack={() => setContainerId(null)} />
    ) : container || logs.showSpecialResultPanel ? (
      <SpecialResultPanel
        {...logs}
        externalTraceRun={externalTraceRun}
        showIteratingDetail={!!iteration}
        setShowIteratingDetailFalse={() => setContainerId(null)}
        iterationResultList={iteration ? getIterationResultList(iteration, list) : undefined}
        iterationResultDurationMap={iteration ? getIterationDurationMap(iteration) : undefined}
        showLoopingDetail={!!loop}
        setShowLoopingDetailFalse={() => setContainerId(null)}
        loopResultList={loop?.details}
        loopResultDurationMap={loop?.loopDurationMap || loop?.execution_metadata?.loop_duration_map}
        loopResultVariableMap={loop?.execution_metadata?.loop_variable_map}
        renderTracingPanel={renderTracingPanel}
      />
    ) : (
      <div
        role="presentation"
        className={cn('py-2', className)}
        onClick={(e) => {
          e.stopPropagation()
          e.nativeEvent.stopImmediatePropagation()
        }}
      >
        {totalElapsedTime != null && (
          <div
            className="mx-4 mb-2 rounded-lg border border-divider-subtle bg-components-panel-bg px-3 py-2"
            title={t(($) => $['tracing.totalTimeTip'], { ns: 'runLog' })}
          >
            <div className="system-xs-medium-uppercase text-text-tertiary">
              {t(($) => $['tracing.totalTime'], { ns: 'runLog' })}
            </div>
            <div className="system-sm-medium text-text-secondary">{`${totalElapsedTime.toFixed(3)}s`}</div>
            <div className="mt-1 system-xs-regular text-text-quaternary">
              {t(($) => $['tracing.totalTimeTip'], { ns: 'runLog' })}
            </div>
          </div>
        )}
        <TracingList
          list={list}
          treeNodes={treeNodes}
          externalTraceRun={externalTraceRun}
          hideNodeInfo={hideNodeInfo}
          hideNodeProcessDetail={hideNodeProcessDetail}
          collapsedNodes={collapsedNodes}
          onToggleCollapse={toggleCollapse}
          onShowIterationDetail={setContainerId}
          onShowLoopDetail={setContainerId}
          onShowRetryDetail={logs.handleShowRetryResultList}
          onShowToolCalls={setContainerId}
          onShowAgentOrToolLog={logs.handleShowAgentOrToolLog}
        />
      </div>
    )

  return (
    <WorkflowToolTracingContext
      value={
        currentWorkflowRun
          ? { workflowRun: currentWorkflowRun, onShowWorkflowTool: setWorkflowTool }
          : null
      }
    >
      <AgentInputTruncationContext value={resolveNodeTitle}>
        {workflowLogRun ? (
          <WorkflowSubagentCallsProvider {...workflowLogRun}>
            {content}
          </WorkflowSubagentCallsProvider>
        ) : previewExecutions ? (
          <WorkflowSubagentCallsContext value={{ kind: 'preview', executions: previewExecutions }}>
            {content}
          </WorkflowSubagentCallsContext>
        ) : workflowDraftAppId ? (
          <WorkflowSubagentCallsContext value={{ kind: 'draft', appId: workflowDraftAppId }}>
            {content}
          </WorkflowSubagentCallsContext>
        ) : (
          content
        )}
      </AgentInputTruncationContext>
    </WorkflowToolTracingContext>
  )
}

function renderTracingPanel(props: TracingPanelProps) {
  return <TracingPanel {...props} />
}

export default TracingPanel
