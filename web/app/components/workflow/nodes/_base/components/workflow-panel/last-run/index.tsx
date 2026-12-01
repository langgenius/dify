'use client'

import type { FC } from 'react'
import type { ResultPanelProps } from '@/app/components/workflow/run/result-panel'
import type { NodeTracing } from '@/types/workflow'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import * as React from 'react'
import { useCallback, useEffect, useState } from 'react'
import { editorResourceAtom } from '@/app/components/workflow/editor-resource/state'
import { isBoundAgentV2Execution } from '@/app/components/workflow/nodes/agent-v2/execution'
import ResultPanel from '@/app/components/workflow/run/result-panel'
import { NodeRunningStatus } from '@/app/components/workflow/types'
import { lastRunQueryOptions } from '@/service/workflow-queries'
import NoData from './no-data'

function getExternalInvocationId(processData: unknown): string | undefined {
  if (typeof processData === 'string') {
    try {
      processData = JSON.parse(processData)
    } catch {
      return undefined
    }
  }
  if (processData === null || typeof processData !== 'object' || Array.isArray(processData))
    return undefined
  if (!('external_invocation_id' in processData)) return undefined
  const invocationId = processData.external_invocation_id
  return typeof invocationId === 'string' &&
    /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i.test(invocationId)
    ? invocationId
    : undefined
}

type Props = Readonly<{
  nodeId: string
  canSingleRun: boolean
  isRunAfterSingleRun: boolean
  updateNodeRunningStatus: (status: NodeRunningStatus) => void
  nodeInfo?: NodeTracing
  runningStatus?: NodeRunningStatus
  onSingleRunClicked: () => void
  singleRunDisabledReason?: string
  singleRunResult?: NodeTracing
  isPaused?: boolean
}> &
  Partial<ResultPanelProps>

const LastRun: FC<Props> = ({
  nodeId,
  canSingleRun,
  isRunAfterSingleRun,
  updateNodeRunningStatus,
  nodeInfo: _nodeInfo,
  runningStatus: oneStepRunRunningStatus,
  onSingleRunClicked,
  singleRunDisabledReason,
  singleRunResult,
  isPaused,
  ...otherResultPanelProps
}) => {
  const finishedStatuses: readonly NodeRunningStatus[] = [
    NodeRunningStatus.Succeeded,
    NodeRunningStatus.Failed,
  ]
  const activeStatuses: readonly NodeRunningStatus[] = [
    NodeRunningStatus.Running,
    NodeRunningStatus.NotStart,
  ]

  const resource = useAtomValue(editorResourceAtom)
  const isOneStepRunSucceed = oneStepRunRunningStatus === NodeRunningStatus.Succeeded
  const isOneStepRunFailed = oneStepRunRunningStatus === NodeRunningStatus.Failed
  // hide page and return to page would lost the oneStepRunRunningStatus
  const [hidePageOneStepFinishedStatus, setHidePageOneStepFinishedStatus] =
    React.useState<NodeRunningStatus | null>(null)
  const [pageHasHide, setPageHasHide] = useState(false)
  const [pageShowed, setPageShowed] = useState(false)

  const hidePageOneStepRunFinished = finishedStatuses.includes(hidePageOneStepFinishedStatus!)
  const canRunLastRun =
    !isRunAfterSingleRun ||
    isOneStepRunSucceed ||
    isOneStepRunFailed ||
    (pageHasHide && hidePageOneStepRunFinished)
  const { data: lastRunResult, isFetching } = useQuery({
    ...lastRunQueryOptions(resource, nodeId),
    enabled: canRunLastRun,
  })
  const hasAuthoritativeLastRun = canRunLastRun && !!lastRunResult
  const isRunning =
    !isPaused &&
    (isRunAfterSingleRun
      ? !hasAuthoritativeLastRun && activeStatuses.includes(oneStepRunRunningStatus!)
      : isFetching)

  const noLastRun = lastRunResult === null
  const runResult = (canRunLastRun ? lastRunResult : singleRunResult) || lastRunResult || {}
  const lastRunNode = runResult as Partial<NodeTracing>
  const invocationId = getExternalInvocationId(lastRunNode.process_data)
  const externalAgentCaptureSource =
    resource.kind === 'app' && invocationId ? { appId: resource.appId, invocationId } : undefined
  const externalTrace =
    resource.kind === 'app' && isBoundAgentV2Execution(lastRunNode) && lastRunNode.id
      ? { appId: resource.appId, kind: 'node' as const, nodeExecutionId: lastRunNode.id }
      : undefined

  let resolvedStatus = (runResult as any).status || otherResultPanelProps.status
  if (isPaused || oneStepRunRunningStatus === NodeRunningStatus.Stopped)
    resolvedStatus = NodeRunningStatus.Stopped
  else if (oneStepRunRunningStatus === NodeRunningStatus.Listening)
    resolvedStatus = NodeRunningStatus.Listening

  const resetHidePageStatus = useCallback(() => {
    setPageHasHide(false)
    setPageShowed(false)
    setHidePageOneStepFinishedStatus(null)
  }, [])
  useEffect(() => {
    if (!pageShowed || !hidePageOneStepFinishedStatus) return

    if (!oneStepRunRunningStatus || oneStepRunRunningStatus === NodeRunningStatus.NotStart) {
      updateNodeRunningStatus(hidePageOneStepFinishedStatus)
      return
    }

    resetHidePageStatus()
  }, [
    hidePageOneStepFinishedStatus,
    oneStepRunRunningStatus,
    pageShowed,
    resetHidePageStatus,
    updateNodeRunningStatus,
  ])

  useEffect(() => {
    const finishedStatuses: readonly NodeRunningStatus[] = [
      NodeRunningStatus.Succeeded,
      NodeRunningStatus.Failed,
    ]

    if (finishedStatuses.includes(oneStepRunRunningStatus!))
      setHidePageOneStepFinishedStatus(oneStepRunRunningStatus!)
  }, [oneStepRunRunningStatus])

  useEffect(() => {
    resetHidePageStatus()
  }, [nodeId, resetHidePageStatus])

  const handlePageVisibilityChange = useCallback(() => {
    if (document.visibilityState === 'hidden') setPageHasHide(true)
    else setPageShowed(true)
  }, [])
  useEffect(() => {
    document.addEventListener('visibilitychange', handlePageVisibilityChange)

    return () => {
      document.removeEventListener('visibilitychange', handlePageVisibilityChange)
    }
  }, [handlePageVisibilityChange])

  if (isFetching && !isRunAfterSingleRun) {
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
          (runResult as any)?.execution_metadata?.total_tokens ||
          otherResultPanelProps?.total_tokens
        }
        created_by={
          (runResult as any)?.created_by_account?.created_by || otherResultPanelProps?.created_by
        }
        nodeInfo={runResult as NodeTracing}
        showSteps={false}
        externalTrace={externalTrace}
        externalAgentCaptureSource={externalAgentCaptureSource}
      />
    </div>
  )
}
export default React.memo(LastRun)
