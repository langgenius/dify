import type { ReactNode } from 'react'
import type { WorkflowLogRun } from './context'
import { useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { isTransientHttpError } from '@/service/http-error'
import { CallPanelFallbackContext, WorkflowSubagentCallsContext } from './context'
import { CallLogLoadError, CallLogLoading } from './load-state'
import { CallPanelHost } from './navigation'

export function WorkflowSubagentCallsProvider({
  appId,
  workflowRunId,
  children,
}: WorkflowLogRun & { children: ReactNode }) {
  const {
    data: nodeExecutionIds,
    isRefetching,
    error,
    refetch,
  } = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get.queryOptions(
      {
        input: { params: { app_id: appId, workflow_run_id: workflowRunId } },
        select: ({ data }) => new Set(data.map((node) => node.node_execution_id)),
        meta: { errorToast: false },
        retry: false,
      },
    ),
  )

  const retryable = error && isTransientHttpError(error)
  const fallback =
    isRefetching && nodeExecutionIds ? (
      <CallLogLoading />
    ) : retryable ? (
      <CallLogLoadError onRetry={() => void refetch()} />
    ) : null

  return (
    <WorkflowSubagentCallsContext
      value={
        nodeExecutionIds && (!error || retryable)
          ? { kind: 'workflow', appId, workflowRunId, nodeExecutionIds }
          : null
      }
    >
      <CallPanelFallbackContext value={fallback}>
        <CallPanelHost key={JSON.stringify([appId, workflowRunId])}>
          {fallback}
          {children}
        </CallPanelHost>
      </CallPanelFallbackContext>
    </WorkflowSubagentCallsContext>
  )
}
