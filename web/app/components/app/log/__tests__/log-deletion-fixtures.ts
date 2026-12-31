import { page } from 'vite-plus/test/browser'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import { clearLogExportSubmissionStorage } from '@/features/log-export/__tests__/test-helpers'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { setupFakeApi } from '@/test/fake-api'
import { logsStateCache } from '../list-query'
import {
  appId,
  renderConversationLogExport,
  sampleConversation,
  taskId,
} from './log-export-fixtures'

export const preview = {
  target_name: 'Support Assistant',
  preview_id: '5394f0be-51b1-461b-9f15-dfa366df4859',
  log_count: 12,
  row_count: 80,
}
export const filters = {
  log_kind: 'conversation' as const,
  start: '2026-11-17T16:00:00.000Z',
  end: '2026-11-25T15:59:59.999999Z',
  end_user_ids: [],
  account_ids: [],
  annotation_status: 'all' as const,
}

export function setupLogDeletion() {
  const fake = setupFakeApi(() => {
    logsStateCache.clear()
    clearLogExportSubmissionStorage(TEST_WORKSPACE_ID, 'conversation', appId)
    return {
      console: {
        apps: {
          byAppId: {
            annotations: { count: { get: () => ({ count: 2 }) } },
            chatConversations: {
              get: () => ({
                data: [sampleConversation],
                total: 1,
                page: 1,
                limit: 10,
                has_more: false,
              }),
              identityOptions: { get: () => ({ data: [] }) },
            },
            completionConversations: {
              get: () => ({ data: [], total: 0, page: 1, limit: 10, has_more: false }),
            },
            conversationLogExports: {
              latest: { get: () => ({ task: null }) },
              preview: { get: () => ({ counts: { conversation_count: 1, message_count: 2 } }) },
              post: () => ({ task_id: taskId, status: 'pending', estimated_rows: 2 }),
              byTaskId: {
                get: () => ({ task_id: taskId, status: 'pending', estimated_rows: 2 }),
                cancel: { post: () => ({ task_id: taskId, status: 'canceled' }) },
              },
            },
            logDeletions: {
              latest: { get: () => ({ task: null }) },
              byTaskId: {
                get: () => deletionTask(filters),
                cancel: { post: () => ({ ...deletionTask(filters), status: 'canceled' as const }) },
              },
              preview: { post: () => preview },
              post: () => deletionTask(filters),
            },
          },
        },
      },
    }
  })

  const confirmation = page.getByRole('alertdialog', { name: 'appLog.deletion.confirmTitle' })
  const input = confirmation.getByRole('textbox')
  const submit = confirmation.getByRole('button', { name: 'appLog.deletion.permanent' })

  async function openDeletion() {
    const { screen, trigger, dialog, queryClient } = await renderConversationLogExport({
      role: 'owner',
      mode: 'advanced-chat',
      timezone: 'Asia/Shanghai',
    })
    await trigger.click()
    await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
    return {
      screen,
      queryClient,
      trigger,
      dialog,
      deletion: fake.console.apps.byAppId.logDeletions,
      proceed: dialog.getByRole('button', { name: 'appLog.deletion.deleteLogs' }),
      retry: dialog.getByRole('button', { name: 'common.operation.retry' }),
    }
  }

  return { fake, confirmation, input, submit, openDeletion }
}
