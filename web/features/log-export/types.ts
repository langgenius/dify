import type {
  LogExportEmailState,
  LogExportProgressResponse,
  LogExportStatus,
} from '@dify/contracts/api/console/apps/types.gen'

export type LogExportKind = 'conversation' | 'workflow' | 'agent'

export type LogExportPhase = 'checking' | 'exporting' | 'retry-status' | 'selecting'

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

export type LogExportCounts = {
  rows: number
  logs?: number
  conversations?: number
}

export type LastLogExportDetails = {
  status: LogExportStatus
  fileUrl?: string
  expiresAt?: string | null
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
