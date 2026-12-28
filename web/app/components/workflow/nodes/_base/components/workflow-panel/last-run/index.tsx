import type { ResultPanelProps } from '@/app/components/workflow/run/result-panel'
import type { NodeTracing } from '@/types/workflow'
import { zGetAppsByAppIdExternalAgentInvocationsByInvocationIdTraceCapturePath } from '@dify/contracts/api/console/apps/zod.gen'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useEffect, useState } from 'react'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import {
  getExternalAgentInvocationId,
  isBoundAgentV2Execution,
  isExternalAgentExecutionForBinding,
} from '@/app/components/workflow/nodes/agent-v2/execution'
import ResultPanel from '@/app/components/workflow/run/result-panel'
import { SubagentCallsSection } from '@/app/components/workflow/run/subagent-calls/section'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { lastRunQueryOptions } from '@/service/workflow-queries'
import NoData from './no-data'

type Props = {
  nodeId: string
  externalAgentId?: string | null
  externalBindingEpoch?: string | null
  pendingExternalExecutionId?: string
  canSingleRun: boolean
  isNativeAgent?: boolean
  isRunAfterSingleRun: boolean
  updateNodeRunningStatus: (status: NodeRunningStatus) => void
  nodeInfo?: NodeTracing
  runningStatus?: NodeRunningStatus
  onSingleRunClicked: () => void
  singleRunDisabledReason?: string
  singleRunResult?: NodeTracing
  isPaused?: boolean
} & Partial<ResultPanelProps>

const isFinishedStatus = (status?: NodeRunningStatus): status is NodeRunningStatus =>
  status === NodeRunningStatus.Succeeded || status === NodeRunningStatus.Failed

const LastRun = ({
  nodeId,
  externalAgentId,
  externalBindingEpoch,
  pendingExternalExecutionId,
  canSingleRun,
  isNativeAgent,
  isRunAfterSingleRun,
  updateNodeRunningStatus,
  nodeInfo,
  runningStatus: oneStepRunRunningStatus,
  onSingleRunClicked,
  singleRunDisabledReason,
  singleRunResult,
  isPaused,
  ...otherResultPanelProps
}: Props) => {
  const activeStatuses: readonly NodeRunningStatus[] = [
    NodeRunningStatus.Running,
    NodeRunningStatus.NotStart,
  ]

  const resource = useAtomValue(editorResourceAtom)
  const isOneStepRunSucceed = oneStepRunRunningStatus === NodeRunningStatus.Succeeded
  const isOneStepRunFailed = oneStepRunRunningStatus === NodeRunningStatus.Failed
  // hide page and return to page would lost the oneStepRunRunningStatus
  const [hidePageOneStepFinishedStatus, setHidePageOneStepFinishedStatus] =
    useState<NodeRunningStatus | null>(() =>
      isFinishedStatus(oneStepRunRunningStatus) ? oneStepRunRunningStatus : null,
    )
  const [pageHasHide, setPageHasHide] = useState(false)
  const [pageShowed, setPageShowed] = useState(false)
  const [prevNodeId, setPrevNodeId] = useState(nodeId)
  const [prevRunningStatus, setPrevRunningStatus] = useState(oneStepRunRunningStatus)

  if (prevNodeId !== nodeId) {
    setPrevNodeId(nodeId)
    setPrevRunningStatus(oneStepRunRunningStatus)
    setPageHasHide(false)
    setPageShowed(false)
    setHidePageOneStepFinishedStatus(
      isFinishedStatus(oneStepRunRunningStatus) ? oneStepRunRunningStatus : null,
    )
  } else if (prevRunningStatus !== oneStepRunRunningStatus) {
    setPrevRunningStatus(oneStepRunRunningStatus)
    const hasStartedNewStatus =
      pageShowed &&
      hidePageOneStepFinishedStatus &&
      oneStepRunRunningStatus &&
      oneStepRunRunningStatus !== NodeRunningStatus.NotStart

    if (hasStartedNewStatus) {
      setPageHasHide(false)
      setPageShowed(false)
      setHidePageOneStepFinishedStatus(
        isFinishedStatus(oneStepRunRunningStatus) ? oneStepRunRunningStatus : null,
      )
    } else if (isFinishedStatus(oneStepRunRunningStatus)) {
      setHidePageOneStepFinishedStatus(oneStepRunRunningStatus)
    }
  }

  const hidePageOneStepRunFinished = isFinishedStatus(hidePageOneStepFinishedStatus ?? undefined)
  const canRunLastRun =
    !isRunAfterSingleRun ||
    isOneStepRunSucceed ||
    isOneStepRunFailed ||
    (pageHasHide && hidePageOneStepRunFinished) ||
    oneStepRunRunningStatus === NodeRunningStatus.Paused ||
    Boolean(singleRunResult && getExternalAgentInvocationId(singleRunResult))
  const expectedExecutionId = pendingExternalExecutionId
  const currentExternalSingleRun =
    externalBindingEpoch &&
    singleRunResult &&
    (expectedExecutionId === singleRunResult.id ||
      (singleRunResult.status !== NodeRunningStatus.Running &&
        singleRunResult.status !== NodeRunningStatus.Paused))
      ? singleRunResult
      : undefined
  const { data: lastRunResult, isFetching } = useQuery({
    ...lastRunQueryOptions(resource, nodeId, externalBindingEpoch),
    enabled: canRunLastRun,
    select: (execution) => {
      if (!execution) return execution
      if (expectedExecutionId) return execution.id === expectedExecutionId ? execution : undefined
      if (externalBindingEpoch === undefined || execution.id === currentExternalSingleRun?.id)
        return execution
      return isExternalAgentExecutionForBinding(execution, externalAgentId, externalBindingEpoch)
        ? execution
        : null
    },
  })
  // Prefer the native Agent response until saved history has a newer execution.
  const currentNativeSingleRun =
    isNativeAgent && isRunAfterSingleRun && singleRunResult?.node_id === nodeId
      ? singleRunResult
      : undefined
  const currentSingleRun = currentNativeSingleRun ?? currentExternalSingleRun
  const displayedLastRun =
    currentSingleRun &&
    (!lastRunResult ||
      (currentSingleRun.id === lastRunResult.id
        ? currentNativeSingleRun !== undefined
        : (currentSingleRun.created_at ?? 0) >= (lastRunResult.created_at ?? 0)))
      ? currentSingleRun
      : lastRunResult
  const hasAuthoritativeLastRun = canRunLastRun && !!displayedLastRun
  const hasExternalLastRun =
    displayedLastRun && Boolean(getExternalAgentInvocationId(displayedLastRun))
  const isRunning =
    !isPaused &&
    (isRunAfterSingleRun
      ? !hasAuthoritativeLastRun && activeStatuses.includes(oneStepRunRunningStatus!)
      : isFetching && !hasExternalLastRun)

  const noLastRun = displayedLastRun === null && !expectedExecutionId
  const runResult = (canRunLastRun ? displayedLastRun : singleRunResult) || displayedLastRun || {}
  const lastRunNode = runResult as Partial<NodeTracing>
  const singleRunDetails =
    isRunAfterSingleRun && nodeInfo?.node_id === nodeId && nodeInfo.details?.length
      ? nodeInfo
      : undefined
  const resultNodeInfo = singleRunDetails
    ? {
        ...(runResult as NodeTracing),
        details: singleRunDetails.details,
        execution_metadata: {
          ...(runResult as NodeTracing).execution_metadata,
          ...singleRunDetails.execution_metadata,
        },
      }
    : (runResult as NodeTracing)
  const externalInvocationId = getExternalAgentInvocationId(lastRunNode)
  const executionTokens = lastRunNode.execution_metadata?.total_tokens
  const externalAgentCaptureSource =
    resource.kind === 'app' &&
    externalInvocationId &&
    zGetAppsByAppIdExternalAgentInvocationsByInvocationIdTraceCapturePath.safeParse({
      app_id: resource.appId,
      invocation_id: externalInvocationId,
    }).success
      ? { appId: resource.appId, invocationId: externalInvocationId }
      : undefined
  const externalTrace =
    resource.kind === 'app' && isBoundAgentV2Execution(lastRunNode) && lastRunNode.id
      ? { appId: resource.appId, kind: 'node' as const, nodeExecutionId: lastRunNode.id }
      : undefined
  const subagentCallSource =
    hasAuthoritativeLastRun &&
    externalTrace &&
    lastRunNode.node_id === nodeId &&
    lastRunNode.status !== NodeRunningStatus.Running &&
    lastRunNode.status !== NodeRunningStatus.Paused &&
    !isFetching
      ? {
          kind: 'draft' as const,
          params: {
            app_id: externalTrace.appId,
            node_id: nodeId,
            node_execution_id: externalTrace.nodeExecutionId,
          },
        }
      : undefined

  let resolvedStatus = (runResult as any).status || otherResultPanelProps.status
  if (isPaused || oneStepRunRunningStatus === NodeRunningStatus.Stopped)
    resolvedStatus = NodeRunningStatus.Stopped
  else if (oneStepRunRunningStatus === NodeRunningStatus.Listening)
    resolvedStatus = NodeRunningStatus.Listening

  useEffect(() => {
    if (!pageShowed || !hidePageOneStepFinishedStatus) return

    if (!oneStepRunRunningStatus || oneStepRunRunningStatus === NodeRunningStatus.NotStart) {
      updateNodeRunningStatus(hidePageOneStepFinishedStatus)
    }
  }, [hidePageOneStepFinishedStatus, oneStepRunRunningStatus, pageShowed, updateNodeRunningStatus])

  const handlePageVisibilityChange = useCallback(() => {
    if (document.visibilityState === 'hidden') {
      setPageHasHide(true)
    } else if (!oneStepRunRunningStatus || oneStepRunRunningStatus === NodeRunningStatus.NotStart) {
      setPageShowed(true)
    } else {
      setPageHasHide(false)
      setPageShowed(false)
      if (!isFinishedStatus(oneStepRunRunningStatus)) setHidePageOneStepFinishedStatus(null)
    }
  }, [oneStepRunRunningStatus])
  useEffect(() => {
    document.addEventListener('visibilitychange', handlePageVisibilityChange)

    return () => {
      document.removeEventListener('visibilitychange', handlePageVisibilityChange)
    }
  }, [handlePageVisibilityChange])

  if (isFetching && !isRunAfterSingleRun && !hasExternalLastRun) {
    return (
      <div className="flex h-0 grow flex-col items-center justify-center">
        <span aria-hidden className="i-ri-loader-2-line size-4 animate-spin text-text-tertiary" />
      </div>
    )
  }

  if (isRunning) return <ResultPanel status="running" showSteps={false} />
  if (!isPaused && (noLastRun || !runResult)) {
    return (
      <NoData
        canSingleRun={canSingleRun}
        onSingleRun={onSingleRunClicked}
        disabledReason={singleRunDisabledReason}
      />
    )
  }

  return (
    <div>
      <ResultPanel
        {...(runResult as any)}
        {...otherResultPanelProps}
        status={resolvedStatus}
        total_tokens={
          externalInvocationId
            ? (executionTokens ?? otherResultPanelProps.total_tokens)
            : executionTokens || otherResultPanelProps.total_tokens
        }
        created_by={
          (runResult as any)?.created_by_account?.created_by || otherResultPanelProps?.created_by
        }
        nodeInfo={resultNodeInfo}
        showSteps={false}
        afterStatus={
          subagentCallSource && (
            <SubagentCallsSection
              key={subagentCallSource.params.node_execution_id}
              source={subagentCallSource}
            />
          )
        }
        externalTrace={externalTrace}
        externalInvocationId={externalInvocationId}
        externalAgentCaptureSource={externalAgentCaptureSource}
      />
    </div>
  )
}
export default memo(LastRun)
