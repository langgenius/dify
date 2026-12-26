import type {
  WorkflowAppLogPartialResponse,
  WorkflowLogExportLatestTaskResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import {
  logExportResultDismissHandlers,
  mockLogExportDownloadUrlResponse,
} from '@/features/log-export/__tests__/test-helpers'
import { setupFakeApi } from '@/test/fake-api'

export const appId = '39fa5551-dc66-483f-9f30-44c178f75983'
export const taskId = '419fd6d3-861f-4159-a7fe-7220fe78a5e2'
export const endUserId = 'bb51d8cd-33cc-4725-a138-986e55176833'
export const olderEndUserId = '16cb273d-77e1-4d68-9eb1-77febdaee097'
export const accountId = '56af1661-03ee-4995-b3c8-4ff981ba39f7'
export const activeDeletion = {
  ...deletionTask({
    log_kind: 'workflow',
    created_at__after: '2026-11-17T16:00:00.000Z',
    created_at__before: '2026-11-25T15:59:59.999999Z',
    end_user_ids: [],
    account_ids: [],
    status: 'succeeded',
  }),
  status: 'processing' as const,
  started_at: new Date().toISOString(),
  estimated_count: 7,
  deleted_log_count: 3,
  deleted_row_count: 3,
}
const log: WorkflowAppLogPartialResponse = {
  id: 'log-1',
  created_at: 1794951000,
  created_by_end_user: {
    id: endUserId,
    type: 'service_api',
    is_anonymous: false,
    session_id: 'customer-001',
  },
}
const logs: WorkflowAppLogPartialResponse[] = [
  log,
  {
    ...log,
    id: 'log-2',
    created_by_end_user: null,
    created_by_account: { id: accountId, name: 'Mia Chen', email: 'mia@example.test' },
  },
]

export function setupWorkflowLogApi() {
  return setupFakeApi(() => {
    let task: WorkflowLogExportLatestTaskResponse | null = null
    return {
      console: {
        workspaces: { current: { logExports: logExportResultDismissHandlers } },
        apps: {
          byAppId: {
            workflowAppLogs: {
              get: () => ({
                data: logs,
                total: logs.length,
                page: 1,
                limit: 10,
                has_more: false,
              }),
              identityOptions: {
                get: ({ query }) => ({
                  data:
                    query.keyword === '042'
                      ? [{ id: olderEndUserId, label: 'customer-042', source: 'end-user' }]
                      : [],
                }),
              },
            },
            logDeletions: {
              latest: { get: () => ({ task: null }) },
              byTaskId: { get: () => activeDeletion },
              preview: {
                post: ({ body }) => {
                  const count =
                    body.filters.log_kind === 'workflow' && body.filters.status === 'failed' ? 0 : 7
                  return {
                    target_name: 'Report Builder',
                    preview_id: count ? '560533d7-8af5-43f9-b8d5-3499df2d6322' : null,
                    log_count: count,
                    row_count: count,
                  }
                },
              },
            },
            workflowLogExports: {
              preview: { get: ({ query }) => ({ row_count: query?.status === 'failed' ? 0 : 3 }) },
              post: ({ body: filters }) => {
                task = {
                  task_id: taskId,
                  status: 'pending',
                  estimated_rows: filters.estimated_rows,
                  identity_labels: filters.identity_labels ?? [],
                  filters: {
                    created_at__after: filters.created_at__after ?? null,
                    created_at__before: filters.created_at__before ?? null,
                    end_user_ids: filters.end_user_ids ?? [],
                    account_ids: filters.account_ids ?? [],
                    status: filters.status ?? null,
                    keyword: null,
                  },
                }
                return { task_id: taskId, status: 'pending', estimated_rows: task.estimated_rows }
              },
              latest: { get: () => ({ task }) },
              byTaskId: {
                get: ({ params }) => {
                  if (params.task_id !== taskId)
                    throw new Error(`Unexpected task_id: ${params.task_id}`)
                  if (!task) throw new Error('The export must be created before reading its status')
                  task = { ...task, status: 'ready' }
                  return { task_id: taskId, status: 'ready', estimated_rows: task.estimated_rows }
                },
                downloadUrl: {
                  post: ({ params }) =>
                    mockLogExportDownloadUrlResponse('workflow', params.app_id, params.task_id),
                },
              },
            },
          },
        },
      },
    }
  })
}
