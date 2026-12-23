'use client'
import type { ExternalTraceRun } from './external-trace-row'
import type {
  AgentLogItemWithChildren,
  IterationDurationMap,
  LoopDurationMap,
  LoopVariableMap,
  NodeTracing,
} from '@/types/workflow'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { use, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import CodeEditor from '@/app/components/workflow/nodes/_base/components/editor/code-editor'
import ErrorHandleTip from '@/app/components/workflow/nodes/_base/components/error-handle/error-handle-tip'
import {
  getExternalAgentCancellationDetails,
  getExternalAgentInvocationId,
  isBoundAgentV2Execution,
  isExternalWaitExecution,
} from '@/app/components/workflow/nodes/agent-v2/execution'
import { CodeLanguage } from '@/app/components/workflow/nodes/code/types'
import { localizeKnowledgeRetrievalV2Error } from '@/app/components/workflow/nodes/knowledge-retrieval-v2/error-message'
import { hasRetryNode } from '@/app/components/workflow/utils/node'
import { useDocLink } from '@/context/i18n'
import { ExternalAgentInvocationTraceDetails } from '@/features/agent-v2/external-agent/invocation-trace'
import BlockIcon from '../block-icon'
import { BlockEnum } from '../types'
import LargeDataAlert from '../variable-inspect/large-data-alert'
import { AgentInputTruncationWarnings } from './agent-input-truncation-warnings'
import { AgentLogTrigger } from './agent-log/agent-log-trigger'
import { ExternalTraceRow } from './external-trace-row'
import IterationLogTrigger from './iteration-log/iteration-log-trigger'
import LoopLogTrigger from './loop-log/loop-log-trigger'
import { WorkflowPauseReasonsContext } from './pause-reasons-context'
import RetryLogTrigger from './retry-log/retry-log-trigger'
import StatusContainer from './status-container'
import { WorkflowSubagentCallsContext } from './subagent-calls/context'
import { SubagentCallsSection } from './subagent-calls/section'
import { getToolCalls, isToolCallHistoryPartial } from './tool-calls/tool-calls'
import { ToolCallsTrigger } from './tool-calls/tool-calls-trigger'
import {
  tracingItemClassName,
  tracingItemHeaderClassName,
  TracingItemStatus,
  tracingItemTitleClassName,
} from './tracing-item'
import { useAgentInputTruncationWarnings } from './use-agent-input-truncation-warnings'
import { WorkflowToolTracingContext } from './workflow-tool-tracing-context'

type Props = {
  readonly className?: string
  readonly nodeInfo: NodeTracing
  readonly allExecutions?: NodeTracing[]
  readonly inMessage?: boolean
  readonly hideInfo?: boolean
  readonly hideProcessDetail?: boolean
  readonly onShowIterationDetail?: (
    detail: NodeTracing[][],
    iterDurationMap: IterationDurationMap,
  ) => void
  readonly onShowLoopDetail?: (
    detail: NodeTracing[][],
    loopDurationMap: LoopDurationMap,
    loopVariableMap: LoopVariableMap,
  ) => void
  readonly onShowRetryDetail?: (detail: NodeTracing[]) => void
  readonly onShowToolCalls?: () => void
  readonly onShowAgentOrToolLog?: (detail?: AgentLogItemWithChildren) => void
  readonly notShowIterationNav?: boolean
  readonly notShowLoopNav?: boolean
  externalTraceRun?: ExternalTraceRun
}

const NodePanel = ({
  className,
  nodeInfo,
  allExecutions,
  inMessage = false,
  hideInfo = false,
  hideProcessDetail,
  onShowIterationDetail,
  onShowLoopDetail,
  onShowRetryDetail,
  onShowToolCalls,
  onShowAgentOrToolLog,
  notShowIterationNav,
  notShowLoopNav,
  externalTraceRun,
}: Props) => {
  const workflowToolTracing = use(WorkflowToolTracingContext)
  const subagentCalls = use(WorkflowSubagentCallsContext)
  const externalInvocationId = getExternalAgentInvocationId(nodeInfo)
  const inputTruncationWarnings = useAgentInputTruncationWarnings(nodeInfo, externalInvocationId)
  const externalCancellation = getExternalAgentCancellationDetails(nodeInfo)
  const pauseReasons = use(WorkflowPauseReasonsContext)
  const externalWaiting =
    nodeInfo.status === 'paused' &&
    !externalCancellation &&
    pauseReasons !== undefined &&
    isExternalWaitExecution(pauseReasons, nodeInfo.id, nodeInfo.node_execution_id)
  const displayStatus = externalWaiting
    ? 'running'
    : nodeInfo.status === 'paused' && externalCancellation
      ? 'stopped'
      : nodeInfo.status
  const [collapseState, doSetCollapseState] = useState<boolean>(() =>
    hideProcessDetail ? true : !nodeInfo.expand,
  )
  const [prevExpand, setPrevExpand] = useState(nodeInfo.expand)
  const [prevHideProcessDetail, setPrevHideProcessDetail] = useState(hideProcessDetail)
  if (prevExpand !== nodeInfo.expand || prevHideProcessDetail !== hideProcessDetail) {
    setPrevExpand(nodeInfo.expand)
    setPrevHideProcessDetail(hideProcessDetail)
    if (!hideProcessDetail) doSetCollapseState(!nodeInfo.expand)
  }
  const setCollapseState = (state: boolean) => {
    if (hideProcessDetail) return
    doSetCollapseState(state)
  }
  const { t } = useTranslation([
    'workflow',
    'workflowLogic',
    'workflowHumanInput',
    'runLog',
    'agentRoster',
    'agentV2',
  ])
  const docLink = useDocLink()
  const detailsId = useId()
  const Header = hideProcessDetail ? 'div' : 'button'
  const statusLabels: Record<string, string> = {
    stop_unconfirmed: t(($) => $['toolCalls.stopUnconfirmed'], { ns: 'agentV2' }),
    succeeded: t(($) => $['tracing.status.succeeded'], { ns: 'workflow' }),
    failed: t(($) => $['tracing.status.failed'], { ns: 'workflow' }),
    stopped: t(($) => $['tracing.status.stopped'], { ns: 'workflow' }),
    paused: t(($) => $['tracing.status.paused'], { ns: 'workflow' }),
    exception: t(($) => $['tracing.status.exception'], { ns: 'workflow' }),
    retry: t(($) => $['nodes.common.retry.retrying'], { ns: 'workflow' }),
    running: t(($) => $['common.running'], { ns: 'workflow' }),
  }

  const getTime = (time: number) => {
    if (time < 1) return `${(time * 1000).toFixed(3)} ms`
    if (time > 60) return `${Math.floor(time / 60)} m ${(time % 60).toFixed(3)} s`
    return `${time.toFixed(3)} s`
  }

  const getTokenCount = (tokens: number) => {
    if (tokens < 1000) return tokens
    if (tokens >= 1000 && tokens < 1000000)
      return `${Number.parseFloat((tokens / 1000).toFixed(3))}K`
    if (tokens >= 1000000) return `${Number.parseFloat((tokens / 1000000).toFixed(3))}M`
  }

  const isIterationNode = nodeInfo.node_type === BlockEnum.Iteration && !!nodeInfo.details?.length
  const isLoopNode = nodeInfo.node_type === BlockEnum.Loop && !!nodeInfo.details?.length
  const isRetryNode = hasRetryNode(nodeInfo.node_type) && !!nodeInfo.retryDetail?.length
  const isAgentNode = nodeInfo.node_type === BlockEnum.Agent && !!nodeInfo.agentLog?.length
  const isToolNode = nodeInfo.node_type === BlockEnum.Tool && !!nodeInfo.agentLog?.length
  const toolCalls = getToolCalls(nodeInfo)
  const previewNode =
    subagentCalls?.kind === 'preview'
      ? subagentCalls.executions.get(nodeInfo.node_execution_id ?? nodeInfo.id)
      : undefined
  const liveSubagentCalls =
    subagentCalls?.kind === 'draft'
      ? nodeInfo.subagentCalls
      : previewNode?.node_id === nodeInfo.node_id
        ? previewNode?.subagentCalls
        : undefined
  const stopRequested = displayStatus === 'stopped' || displayStatus === 'stop_unconfirmed'
  // Aborted executions can lack the binding in process_data.
  const stoppedAgent =
    stopRequested &&
    (nodeInfo.node_type === BlockEnum.Agent || nodeInfo.node_type === BlockEnum.AgentV2)
  const subagentCallSource =
    subagentCalls?.kind === 'workflow' && subagentCalls.nodeExecutionIds.has(nodeInfo.id)
      ? {
          kind: 'workflow' as const,
          params: {
            app_id: subagentCalls.appId,
            workflow_run_id: subagentCalls.workflowRunId,
            node_execution_id: nodeInfo.id,
          },
        }
      : subagentCalls?.kind === 'draft' &&
          nodeInfo.status !== 'running' &&
          nodeInfo.status !== 'paused' &&
          (liveSubagentCalls?.length || stoppedAgent || isBoundAgentV2Execution(nodeInfo))
        ? {
            kind: 'draft' as const,
            params: {
              app_id: subagentCalls.appId,
              node_id: nodeInfo.node_id,
              node_execution_id: nodeInfo.id,
            },
          }
        : undefined

  const localizedError = localizeKnowledgeRetrievalV2Error(nodeInfo.error, (key) =>
    t(($) => $[key], { ns: 'workflow' }),
  )

  const inputsTitle = useMemo(() => {
    let text: string = t(($) => $['common.input'], { ns: 'workflow' })
    if (nodeInfo.node_type === BlockEnum.Loop)
      text = t(($) => $['nodes.loop.initialLoopVariables'], { ns: 'workflowLogic' })
    return text.toLocaleUpperCase()
  }, [nodeInfo.node_type, t])
  const processDataTitle = t(($) => $['common.processData'], { ns: 'workflow' }).toLocaleUpperCase()
  const outputTitle = useMemo(() => {
    let text: string = t(($) => $['common.output'], { ns: 'workflow' })
    if (nodeInfo.node_type === BlockEnum.Loop)
      text = t(($) => $['nodes.loop.finalLoopVariables'], { ns: 'workflowLogic' })
    return text.toLocaleUpperCase()
  }, [nodeInfo.node_type, t])

  return (
    <div className={cn('px-2 py-1', className)}>
      <div className={tracingItemClassName} data-open={collapseState ? undefined : ''}>
        <Header
          type={hideProcessDetail ? undefined : 'button'}
          aria-expanded={hideProcessDetail ? undefined : !collapseState}
          aria-controls={hideProcessDetail ? undefined : detailsId}
          className={cn(
            tracingItemHeaderClassName,
            'rounded-[10px]',
            !hideProcessDetail &&
              'focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
            hideInfo && 'ps-2',
            'aria-expanded:pb-1',
          )}
          onClick={hideProcessDetail ? undefined : () => setCollapseState(!collapseState)}
        >
          {!hideProcessDetail && (
            <span
              aria-hidden="true"
              className={cn(
                'me-1 i-ri-arrow-right-s-line size-4 shrink-0 text-text-quaternary transition-all group-hover:text-text-tertiary',
                !collapseState && 'rotate-90',
              )}
            />
          )}
          <BlockIcon
            size={inMessage ? 'xs' : 'sm'}
            className={cn('me-2 shrink-0', inMessage && 'me-1!')}
            type={nodeInfo.node_type}
            toolIcon={nodeInfo.extras?.icon || nodeInfo.extras}
          />
          <span className={cn(tracingItemTitleClassName, hideInfo && 'text-xs!')}>
            {nodeInfo.title}
          </span>
          {!['running', 'paused'].includes(displayStatus) && !hideInfo && (
            <div className="ms-2 shrink-0 system-xs-regular text-text-tertiary">
              {nodeInfo.execution_metadata?.total_tokens
                ? `${getTokenCount(nodeInfo.execution_metadata?.total_tokens || 0)} tokens · `
                : ''}
              {externalInvocationId && nodeInfo.elapsed_time == null
                ? t(($) => $['external.overview.testRun.notProvided'], { ns: 'agentRoster' })
                : getTime(nodeInfo.elapsed_time ?? 0)}
            </div>
          )}
          <TracingItemStatus
            status={displayStatus}
            label={statusLabels[displayStatus]}
            className="ms-2"
          />
        </Header>
        {!hideProcessDetail && (
          <div id={detailsId} hidden={collapseState} className="px-1 pb-1">
            {!collapseState && (
              <div className="flex flex-col gap-1">
                <div className={cn('empty:hidden', hideInfo && 'px-2! py-0.5!')}>
                  {displayStatus === 'stop_unconfirmed' && (
                    <StatusContainer status="stopped">
                      {statusLabels.stop_unconfirmed}
                    </StatusContainer>
                  )}
                  {displayStatus === 'stopped' && (
                    <StatusContainer status="stopped">
                      {t(($) => $['tracing.stopBy'], {
                        ns: 'workflow',
                        user: nodeInfo.created_by ? nodeInfo.created_by.name : 'N/A',
                      })}
                    </StatusContainer>
                  )}
                  {displayStatus === 'exception' && (
                    <StatusContainer status="stopped">
                      {localizedError}
                      <TextLink href={docLink('/use-dify/debug/error-type')} target="_blank">
                        {t(($) => $['common.learnMore'], { ns: 'workflow' })}
                      </TextLink>
                    </StatusContainer>
                  )}
                  {displayStatus === 'failed' && (
                    <StatusContainer status="failed">{localizedError}</StatusContainer>
                  )}
                  {displayStatus === 'retry' && (
                    <StatusContainer status="failed">{localizedError}</StatusContainer>
                  )}
                  {displayStatus === 'paused' && (
                    <StatusContainer status="paused">
                      <div className="system-xs-regular text-text-warning">
                        {externalInvocationId
                          ? t(($) => $['external.workflow.waiting'], { ns: 'agentRoster' })
                          : t(($) => $['nodes.humanInput.log.reasonContent'], {
                              ns: 'workflowHumanInput',
                            })}
                      </div>
                    </StatusContainer>
                  )}
                </div>
                {isIterationNode && !notShowIterationNav && onShowIterationDetail && (
                  <IterationLogTrigger
                    nodeInfo={nodeInfo}
                    allExecutions={allExecutions}
                    onShowIterationResultList={onShowIterationDetail}
                  />
                )}
                {isLoopNode && !notShowLoopNav && onShowLoopDetail && (
                  <LoopLogTrigger nodeInfo={nodeInfo} onShowLoopResultList={onShowLoopDetail} />
                )}
                {isRetryNode && onShowRetryDetail && (
                  <RetryLogTrigger nodeInfo={nodeInfo} onShowRetryResultList={onShowRetryDetail} />
                )}
                {(!!toolCalls.length || isToolCallHistoryPartial(nodeInfo)) && onShowToolCalls && (
                  <ToolCallsTrigger toolCalls={toolCalls} onShowToolCalls={onShowToolCalls} />
                )}
                {(subagentCallSource || !!liveSubagentCalls?.length) && (
                  <SubagentCallsSection
                    caller={{
                      title: nodeInfo.title,
                      icon: <BlockIcon type={nodeInfo.node_type} className="shrink-0" />,
                    }}
                    source={subagentCallSource}
                    liveCalls={liveSubagentCalls}
                    stopRequested={stopRequested}
                  />
                )}
                {(isAgentNode || isToolNode) && onShowAgentOrToolLog && (
                  <AgentLogTrigger
                    nodeInfo={nodeInfo}
                    onShowAgentOrToolLog={onShowAgentOrToolLog}
                  />
                )}
                {/* ponytail: enable retry drilldown when traces carry invocation identity. */}
                {nodeInfo.node_type === BlockEnum.Tool &&
                  nodeInfo.status !== 'retry' &&
                  nodeInfo.extras?.workflow_tool === true &&
                  workflowToolTracing && (
                    <Button
                      variant="ghost"
                      className="w-full justify-between"
                      onClick={() => workflowToolTracing.onShowWorkflowTool(nodeInfo)}
                    >
                      {t(($) => $.tracing, { ns: 'runLog' })}
                      <span aria-hidden className="i-ri-arrow-right-line size-4" />
                    </Button>
                  )}
                {isBoundAgentV2Execution(nodeInfo) && externalTraceRun && (
                  <dl className="empty:hidden">
                    <ExternalTraceRow
                      source={{
                        ...externalTraceRun,
                        kind: 'workflow',
                        nodeExecutionId: nodeInfo.id,
                      }}
                      subject={nodeInfo.title}
                    />
                  </dl>
                )}
                {externalInvocationId && (
                  <ExternalAgentInvocationTraceDetails
                    key={externalInvocationId}
                    invocationId={externalInvocationId}
                  />
                )}
                {externalCancellation && (
                  <div className="rounded-lg border border-divider-subtle bg-components-panel-bg px-3 py-2.5">
                    <div className="mb-1.5 system-xs-semibold text-text-primary">
                      {t(($) => $['external.workflow.externalTask'], { ns: 'agentRoster' })}
                    </div>
                    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 system-xs-regular">
                      {externalCancellation.externalTaskId && (
                        <>
                          <dt className="text-text-tertiary">
                            {t(($) => $['external.workflow.taskId'], { ns: 'agentRoster' })}
                          </dt>
                          <dd className="break-all text-text-primary">
                            {externalCancellation.externalTaskId}
                          </dd>
                        </>
                      )}
                      <dt className="text-text-tertiary">
                        {t(($) => $['external.workflow.cancellation'], { ns: 'agentRoster' })}
                      </dt>
                      <dd className="text-text-primary">
                        {t(($) => $['external.workflow.cancellationRequestSent'], {
                          ns: 'agentRoster',
                        })}
                      </dd>
                    </dl>
                  </div>
                )}
                {(nodeInfo.inputs || inputTruncationWarnings) && (
                  <div>
                    <CodeEditor
                      readOnly
                      title={<div>{inputsTitle}</div>}
                      language={CodeLanguage.json}
                      value={nodeInfo.inputs}
                      isJSONStringifyBeauty
                      tip={
                        inputTruncationWarnings && (
                          <AgentInputTruncationWarnings {...inputTruncationWarnings} />
                        )
                      }
                      footer={
                        nodeInfo.inputs_truncated && (
                          <LargeDataAlert textHasNoExport className="mx-1 mt-2 mb-1" />
                        )
                      }
                    />
                  </div>
                )}
                {nodeInfo.process_data && (
                  <div>
                    <CodeEditor
                      readOnly
                      showFileList
                      title={<div>{processDataTitle}</div>}
                      language={CodeLanguage.json}
                      value={nodeInfo.process_data}
                      isJSONStringifyBeauty
                    />
                  </div>
                )}
                {nodeInfo.outputs && (
                  <div>
                    <CodeEditor
                      readOnly
                      showFileList
                      title={<div>{outputTitle}</div>}
                      language={CodeLanguage.json}
                      value={nodeInfo.outputs}
                      isJSONStringifyBeauty
                      tip={<ErrorHandleTip type={nodeInfo.execution_metadata?.error_strategy} />}
                      footer={
                        nodeInfo.outputs_truncated && (
                          <LargeDataAlert
                            textHasNoExport
                            downloadUrl={nodeInfo.outputs_full_content?.download_url}
                            className="mx-1 mt-2 mb-1"
                          />
                        )
                      }
                    />
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default NodePanel
