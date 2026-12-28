import type {
  LogExportEmailState,
  LogExportProgressResponse,
  LogExportStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ConsoleClientContext } from '@dify/web-sdk/console'
import type { ProcedureUtils } from '@orpc/tanstack-query'

export type LogExportKind = 'conversation' | 'workflow' | 'agent'

export type LogExportPhase = 'checking' | 'exporting' | 'retry-status' | 'selecting' | 'upgrade'

export type LogExportTaskStatus = {
  task_id: string
  status: LogExportStatus
  progress?: LogExportProgressResponse | null
  estimated_rows?: number | null
  email_notification?: LogExportEmailState | null
}

export type LogExportLatestTask = Omit<LogExportTaskStatus, 'email_notification'> & {
  expires_at?: string | null
}

export type LogExportSubmission<TInput> = {
  taskId: string
  input: TInput
  storageKey?: string
  timezone?: string
}

export type LogExportCounts = {
  rows: number
  rowUnit?: 'runs' | 'messages'
  logs?: number
  conversations?: number
}

export type LastLogExportDetails = {
  task: LogExportLatestTask
  onDownload?: () => void
  downloading?: boolean
  start?: string | null
  end?: string | null
  keyword?: string | null
  statusLabel?: string
  identities: string[]
  sources?: string[]
  onViewProgress?: () => void
}

export type LogExportCancellation = {
  pending: boolean
  error: unknown
  onCancel: () => void
}

export type LogExportEmailNotification = {
  state: LogExportEmailState
  pending: boolean
  updateError: unknown
  onChange: (enabled: boolean) => void
}

type LogExportTaskInput<TParams extends { task_id: string }> = { params: TParams }

export type LogExportCancelProcedure<TParams extends { task_id: string }, TError> = ProcedureUtils<
  ConsoleClientContext,
  LogExportTaskInput<TParams>,
  LogExportTaskStatus,
  TError
>

export type LogExportTaskProcedures<TParams extends { task_id: string }, TError> = {
  get: ProcedureUtils<
    ConsoleClientContext,
    LogExportTaskInput<TParams>,
    LogExportTaskStatus,
    TError
  >
  put: ProcedureUtils<
    ConsoleClientContext,
    LogExportTaskInput<TParams> & { body: { enabled: boolean } },
    { email_notification: LogExportEmailState },
    TError
  >
}

export type LogExportProcedures<
  TParams extends Record<string, string>,
  TPreviewQuery,
  TPreviewData,
  TCreateBody,
  TTask extends LogExportTaskStatus,
  TLatestTask extends LogExportLatestTask,
  TError,
> = {
  latest: {
    get: ProcedureUtils<
      ConsoleClientContext,
      { params: TParams },
      { task: TLatestTask | null },
      TError
    >
  }
  preview: {
    get: ProcedureUtils<
      ConsoleClientContext,
      { params: TParams; query?: TPreviewQuery },
      TPreviewData,
      TError
    >
  }
  post: ProcedureUtils<ConsoleClientContext, { params: TParams; body: TCreateBody }, TTask, TError>
  byTaskId: LogExportTaskProcedures<TParams & { task_id: string }, TError> & {
    cancel: {
      post: LogExportCancelProcedure<TParams & { task_id: string }, TError>
    }
  }
}
