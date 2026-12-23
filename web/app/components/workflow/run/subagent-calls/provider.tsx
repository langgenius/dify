import type { ReactNode } from 'react'
import type { WorkflowLogRun } from './context'
import { useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { WorkflowSubagentCallsContext } from './context'

export function WorkflowSubagentCallsProvider({
  appId,
  workflowRunId,
  children,
}: WorkflowLogRun & { children: ReactNode }) {
  const { data: nodeExecutionIds, isSuccess } = useQuery(
    consoleQuery.apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get.queryOptions(
      {
        input: { params: { app_id: appId, workflow_run_id: workflowRunId } },
        select: ({ data }) => new Set(data.map((node) => node.node_execution_id)),
        meta: { errorToast: false },
        retry: false,
      },
    ),
  )

  return (
    <WorkflowSubagentCallsContext
      value={isSuccess ? { kind: 'workflow', appId, workflowRunId, nodeExecutionIds } : null}
    >
      {children}
    </WorkflowSubagentCallsContext>
  )
}
