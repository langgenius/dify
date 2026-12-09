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
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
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
import StatusContainer from '@/app/components/workflow/run/status-container'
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
  onShowAgentOrToolLog,
  notShowIterationNav,
  notShowLoopNav,
  externalTraceRun,
}: Props) => {
  const workflowToolTracing = use(WorkflowToolTracingContext)
  const externalInvocationId = getExternalAgentInvocationId(nodeInfo)
  const externalCancellation = getExternalAgentCancellationDetails(nodeInfo)
  const inputTruncationWarnings = useAgentInputTruncationWarnings(nodeInfo, externalInvocationId)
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
  ])
  const docLink = useDocLink()
  const detailsId = useId()
  const Header = hideProcessDetail ? 'div' : 'button'
  const statusLabels: Record<string, string> = {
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
      <div className="group rounded-[10px] border border-components-panel-border bg-background-default shadow-xs transition-all hover:shadow-md">
        <Tooltip>
          <TooltipTrigger
            render={
              <Header
                type={hideProcessDetail ? undefined : 'button'}
                aria-expanded={hideProcessDetail ? undefined : !collapseState}
                aria-controls={hideProcessDetail ? undefined : detailsId}
                className={cn(
                  'flex w-full items-center rounded-[10px] ps-1 pe-3 text-start',
                  !hideProcessDetail &&
                    'focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                  hideInfo ? 'py-2 ps-2' : 'py-1.5',
                  !collapseState && (hideInfo ? 'pb-1!' : 'pb-1.5!'),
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
                <span
                  className={cn(
                    'min-w-0 grow truncate system-xs-semibold-uppercase text-text-secondary',
                    hideInfo && 'text-xs!',
                  )}
                >
                  {nodeInfo.title}
                </span>
                {!['running', 'paused'].includes(displayStatus) && !hideInfo && (
                  <div className="shrink-0 system-xs-regular text-text-tertiary">
                    {nodeInfo.execution_metadata?.total_tokens
                      ? `${getTokenCount(nodeInfo.execution_metadata?.total_tokens || 0)} tokens · `
                      : ''}
                    {externalInvocationId && nodeInfo.elapsed_time == null
                      ? t(($) => $['external.overview.testRun.notProvided'], { ns: 'agentRoster' })
                      : getTime(nodeInfo.elapsed_time ?? 0)}
                  </div>
                )}
                {displayStatus !== 'running' && statusLabels[displayStatus] && (
                  <span className="sr-only">{statusLabels[displayStatus]}</span>
                )}
                {displayStatus === 'succeeded' && (
                  <span
                    aria-hidden="true"
                    className="ms-2 i-ri-checkbox-circle-fill size-3.5 shrink-0 text-text-success"
                  />
                )}
                {displayStatus === 'failed' && (
                  <span
                    aria-hidden="true"
                    className="ms-2 i-ri-error-warning-fill size-3.5 shrink-0 text-text-destructive"
                  />
                )}
                {displayStatus === 'stopped' && (
                  <span
                    aria-hidden="true"
                    className={cn(
                      'ms-2 i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary',
                      inMessage && 'size-3.5',
                    )}
                  />
                )}
                {displayStatus === 'paused' && (
                  <span
                    aria-hidden="true"
                    className={cn(
                      'ms-2 i-ri-pause-circle-fill size-4 shrink-0 text-text-warning-secondary',
                      inMessage && 'size-3.5',
                    )}
                  />
                )}
                {displayStatus === 'exception' && (
                  <span
                    aria-hidden="true"
                    className={cn(
                      'ms-2 i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary',
                      inMessage && 'size-3.5',
                    )}
                  />
                )}
                {displayStatus === 'running' && (
                  <div className="flex shrink-0 items-center text-[13px] leading-4 font-medium text-text-accent">
                    <span className="me-2 text-xs font-normal">{statusLabels.running}</span>
                    <span aria-hidden="true" className="i-ri-loader-2-line size-3.5 animate-spin" />
                  </div>
                )}
              </Header>
            }
          />
          <TooltipContent>{nodeInfo.title}</TooltipContent>
        </Tooltip>
        {!hideProcessDetail && (
          <div id={detailsId} hidden={collapseState} className="px-1 pb-1">
            {!collapseState && (
              <>
                {/* The nav to the iteration detail */}
                {isIterationNode && !notShowIterationNav && onShowIterationDetail && (
                  <IterationLogTrigger
                    nodeInfo={nodeInfo}
                    allExecutions={allExecutions}
                    onShowIterationResultList={onShowIterationDetail}
                  />
                )}
                {/* The nav to the Loop detail */}
                {isLoopNode && !notShowLoopNav && onShowLoopDetail && (
                  <LoopLogTrigger nodeInfo={nodeInfo} onShowLoopResultList={onShowLoopDetail} />
                )}
                {isRetryNode && onShowRetryDetail && (
                  <RetryLogTrigger nodeInfo={nodeInfo} onShowRetryResultList={onShowRetryDetail} />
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
                      className="mb-1 w-full justify-between"
                      onClick={() => workflowToolTracing.onShowWorkflowTool(nodeInfo)}
                    >
                      {t(($) => $.tracing, { ns: 'runLog' })}
                      <span aria-hidden className="i-ri-arrow-right-line size-4" />
                    </Button>
                  )}
                {isBoundAgentV2Execution(nodeInfo) && externalTraceRun && (
                  <dl>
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
                <div className={cn('mb-1', hideInfo && 'px-2! py-0.5!')}>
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
                {externalCancellation && (
                  <div className="mb-1 rounded-lg border border-divider-subtle bg-components-panel-bg px-3 py-2.5">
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
                  <div className={cn('mb-1')}>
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
                  <div className={cn('mb-1')}>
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
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export default NodePanel
