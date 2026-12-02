import type { ProcedureUtils } from '@orpc/tanstack-query'
import type { ConsoleClientContext } from '@/service/console'
import { API_PREFIX } from '@/config'
import { basePath } from '@/utils/var'

export type LogExportKind = 'conversation' | 'workflow' | 'agent'
export type LogExportStatus = 'pending' | 'processing' | 'ready' | 'failed' | 'canceled'
export type LogExportStage = 'preparing' | 'writing' | 'uploading'
export type LogExportEmailState = 'off' | 'waiting' | 'queued'

export type LogExportTaskProgress = {
  stage: LogExportStage
  rows_written: number
}

export type LogExportCreatedTask = {
  task_id: string
  status: 'pending'
  estimated_rows?: number | null
}

export type LogExportTaskStatus = {
  task_id: string
  status: LogExportStatus
  progress?: LogExportTaskProgress | null
  estimated_rows?: number | null
  email_notification?: LogExportEmailState | null
}

export type LogExportLatestTask = {
  task_id: string
  status: LogExportStatus
  progress?: LogExportTaskProgress | null
  estimated_rows?: number | null
  expires_at?: string | null
}

export type LogExportCounts = {
  rows: number
  logs?: number
  conversations?: number
}

export type LastLogExportDetails = {
  status: LogExportStatus
  fileUrl: string
  expiresAt?: string | null
  start?: string | null
  end?: string | null
  keyword?: string | null
  statusLabel?: string
  identities: string[]
  sources?: string[]
  onViewProgress?: () => void
}

export type LogExportStatusApi<TParams extends Record<string, string>, TError = Error> = {
  get: ProcedureUtils<
    ConsoleClientContext,
    { params: TParams & { task_id: string } },
    LogExportTaskStatus,
    TError
  >
  put: ProcedureUtils<
    ConsoleClientContext,
    { params: TParams & { task_id: string }; body: { enabled: boolean } },
    { email_notification: LogExportEmailState },
    TError
  >
  cancel: {
    post: ProcedureUtils<
      ConsoleClientContext,
      { params: TParams & { task_id: string } },
      LogExportTaskStatus,
      TError
    >
  }
}

export type LogExportApiNamespace<
  TParams extends Record<string, string>,
  TPreviewQuery,
  TPreviewData,
  TLatestTask extends LogExportLatestTask,
  TCreateBody,
  TLatestError = Error,
  TPreviewError = Error,
  TCreateError = Error,
  TStatusError = Error,
> = {
  latest: {
    get: ProcedureUtils<
      ConsoleClientContext,
      { params: TParams },
      { task: TLatestTask | null },
      TLatestError
    >
  }
  preview: {
    get: ProcedureUtils<
      ConsoleClientContext,
      { params: TParams; query?: TPreviewQuery },
      TPreviewData,
      TPreviewError
    >
  }
  post: ProcedureUtils<
    ConsoleClientContext,
    { params: TParams; body: TCreateBody },
    LogExportCreatedTask,
    TCreateError
  >
  byTaskId: LogExportStatusApi<TParams, TStatusError>
}

export function isLogExportActive(status: LogExportStatus | undefined) {
  return status === 'pending' || status === 'processing'
}

export function logExportDownloadHref({
  workspaceId,
  kind,
  appId,
  taskId,
}: {
  workspaceId?: string
  kind: LogExportKind
  appId: string
  taskId: string
}) {
  if (workspaceId) return `${basePath}/log-exports/${workspaceId}/${kind}/${appId}/${taskId}`
  return kind === 'agent'
    ? `${API_PREFIX}/agent/${appId}/log-exports/${taskId}/file`
    : `${API_PREFIX}/apps/${appId}/${kind}-log-exports/${taskId}/file`
}

export function toIntlLocale(locale: string) {
  return locale.replace('_', '-')
}
