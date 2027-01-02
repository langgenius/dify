import type { ReactNode } from 'react'
import type { WorkflowLogRun } from './context'
import { useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { CallPanelFallbackContext, WorkflowSubagentCallsContext } from './context'
import { CallLogLoadError, CallLogLoading } from './load-state'
import { CallPanelHost } from './navigation'
import { shouldShowCallRetry } from './use-call-logs'

export function WorkflowSubagentCallsProvider({
  appId,
  workflowRunId,
  children,
}: WorkflowLogRun & { children: ReactNode }) {
  const index = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get.queryOptions(
      {
        input: { params: { app_id: appId, workflow_run_id: workflowRunId } },
        select: ({ data }) => new Set(data.map((node) => node.node_execution_id)),
        meta: { errorToast: false },
        retry: false,
      },
    ),
  )

  const nodeExecutionIds = index.data
  const retryable = shouldShowCallRetry(index)
  const fallback = retryable ? (
    <CallLogLoadError loading={index.isFetching} onRetry={() => void index.refetch()} />
  ) : index.isRefetching && nodeExecutionIds ? (
    <CallLogLoading announce />
  ) : null

  return (
    <WorkflowSubagentCallsContext
      value={
        nodeExecutionIds && (!index.error || retryable)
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
