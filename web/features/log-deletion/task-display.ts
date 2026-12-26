import type { LogDeletionTaskResponse } from '@dify/contracts/api/console/apps/types.gen'
import { useTranslation } from 'react-i18next'
import { useLogCountSummary } from '@/features/logs/log-counts'

const statusKeys = {
  pending: 'deletion.queued',
  processing: 'deletion.processing',
  completed: 'deletion.completed',
  canceled: 'deletion.canceled',
  failed: 'deletion.failed',
} as const

export function isDeletionActive(task: LogDeletionTaskResponse) {
  return task.status === 'pending' || task.status === 'processing'
}

export function useDeletionStatus(task: LogDeletionTaskResponse) {
  const { t } = useTranslation(['appLog'])
  const stopping = task.cancel_requested && isDeletionActive(task)
  return t(($) => $[stopping ? 'deletion.stopping' : statusKeys[task.status]])
}

export function useDeletionCounts(task: LogDeletionTaskResponse) {
  const { t } = useTranslation(['appLog'])
  const counts = useLogCountSummary(
    task.filters.log_kind === 'workflow'
      ? { rows: task.deleted_log_count, rowUnit: 'runs' }
      : {
          conversations: task.deleted_log_count,
          rows: task.deleted_row_count,
          rowUnit: 'messages',
        },
  )
  const skipped = t(
    ($) =>
      $[
        task.filters.log_kind === 'workflow'
          ? 'export.previewRunCount'
          : 'export.previewConversationCount'
      ],
    { count: task.skipped_count },
  )
  return [
    t(($) => $['deletion.deleted'], { counts }),
    t(($) => $['deletion.skipped'], { counts: skipped }),
  ].join(' · ')
}
