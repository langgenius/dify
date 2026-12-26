import type {
  LogExportResultResponse,
  LogExportRetryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { LogExportResultScope } from './result-state'
import type { LogExportCancelProcedure, LogExportTaskProcedures } from './types'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { consoleQuery } from '@/service/console'
import { LogDialogHeader } from './dialog'
import { LogExportProgress } from './progress-content'
import { logExportResultApi, logExportResultInput } from './result-state'
import { useLogExportCancellation } from './use-log-export'

type RetryProps = {
  open: boolean
  result: LogExportResultResponse
  initialTask: LogExportRetryResponse
  scope: LogExportResultScope
  onClose: () => void
}

export function LogExportResultRetryContent(props: RetryProps) {
  const { result } = props
  switch (result.kind) {
    case 'agent':
      return (
        <RetryProgress
          {...props}
          targetParams={{ agent_id: result.app_id }}
          byTaskId={consoleQuery.agent.byAgentId.logExports.byTaskId}
        />
      )
    case 'workflow':
      return (
        <RetryProgress
          {...props}
          targetParams={{ app_id: result.app_id }}
          byTaskId={consoleQuery.apps.byAppId.workflowLogExports.byTaskId}
        />
      )
    case 'conversation':
      return (
        <RetryProgress
          {...props}
          targetParams={{ app_id: result.app_id }}
          byTaskId={consoleQuery.apps.byAppId.conversationLogExports.byTaskId}
        />
      )
  }
}

function RetryProgress<TParams extends Record<string, string>, TError>({
  open,
  result,
  initialTask,
  scope,
  onClose,
  targetParams,
  byTaskId,
}: RetryProps & {
  targetParams: TParams
  byTaskId: LogExportTaskProcedures<TParams & { task_id: string }, TError> & {
    cancel: { post: LogExportCancelProcedure<TParams & { task_id: string }, TError> }
  }
}) {
  const [task, setTask] = useState(initialTask)
  const retry = useMutation(
    logExportResultApi.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: setTask,
    }),
  )
  const cancellation = useLogExportCancellation({
    cancel: byTaskId.cancel.post,
    onCanceled: onClose,
  })
  return (
    <>
      <LogDialogHeader
        appName={result.app_name}
        progressTaskId={task.task_id}
        submitting={retry.isPending}
      />
      <LogExportProgress
        key={task.task_id}
        kind={result.kind}
        targetId={result.app_id}
        workspaceId={scope.workspace_id}
        byTaskId={byTaskId}
        params={{ ...targetParams, task_id: task.task_id }}
        open={open}
        initialTask={task}
        cancellation={cancellation}
        retryExport={{
          pending: retry.isPending,
          creating: retry.isPending,
          requiresStatusCheck: false,
          error: retry.error,
          onRetry: () =>
            retry.mutate(logExportResultInput(result.kind, result.app_id, task.task_id, scope)),
        }}
      />
    </>
  )
}
