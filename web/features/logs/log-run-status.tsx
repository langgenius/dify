import type {
  WorkflowExecutionStatus,
  WorkflowRunForLogResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { StatusDotStatus } from '@langgenius/dify-ui/status-dot'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useTranslation } from 'react-i18next'
import { LogCellPlaceholder, LogCellText } from './log-table'

const statusDots = {
  succeeded: 'success',
  'partial-succeeded': 'success',
  failed: 'error',
  paused: 'warning',
  stopped: 'warning',
  scheduled: 'disabled',
  running: 'normal',
} satisfies Record<WorkflowExecutionStatus, StatusDotStatus>

const statusColors = {
  success: 'text-util-colors-green-green-600',
  error: 'text-util-colors-red-red-600',
  warning: 'text-util-colors-warning-warning-600',
  disabled: 'text-text-secondary',
  normal: 'text-util-colors-blue-light-blue-light-600',
} satisfies Record<StatusDotStatus, string>

function isRunStatus(status: string): status is WorkflowExecutionStatus {
  return Object.hasOwn(statusDots, status)
}

type LogRunStatusProps = {
  status: WorkflowRunForLogResponse['status']
  failureCount?: number
}

export function LogRunStatus({ status, failureCount }: LogRunStatusProps) {
  const { t } = useTranslation(['appLog'])
  if (!status || !isRunStatus(status)) return <LogCellPlaceholder />

  const dot = statusDots[status]
  const label =
    status === 'failed' && failureCount != null
      ? t(($) => $['status.failureCount'], { count: failureCount })
      : t(($) => $[`status.${status}`])

  return (
    <div className="flex items-center gap-1 system-xs-semibold-uppercase">
      <StatusDot status={dot} />
      <LogCellText value={label} className={statusColors[dot]} />
    </div>
  )
}
