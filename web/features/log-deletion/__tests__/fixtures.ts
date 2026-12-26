import type { LogDeletionTaskResponse } from '@dify/contracts/api/console/apps/types.gen'

export function deletionTask(filters: LogDeletionTaskResponse['filters']): LogDeletionTaskResponse {
  const now = new Date().toISOString()
  return {
    task_id: 'fa512f20-5b84-44d9-8fd3-08ad0911779b',
    status: 'pending',
    requested_by: '3b2c8333-0192-48e2-a2ae-1823f9f6ec79',
    filters,
    cancel_requested: false,
    created_at: now,
    cutoff_at: now,
    started_at: null,
    completed_at: null,
    updated_at: now,
    estimated_count: 2,
    deleted_log_count: 0,
    deleted_row_count: 0,
    skipped_count: 0,
    error_code: null,
    error_message: null,
  }
}
