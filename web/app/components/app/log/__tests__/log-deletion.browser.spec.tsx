import { page, userEvent } from 'vite-plus/test/browser'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { logsStateCache } from '../list-query'
import {
  appId,
  renderConversationLogExport,
  sampleConversation,
  taskId,
} from './log-export-fixtures'

// boundary: Keep semantic keys for controls and mark translations ready for the log list.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const mock = createReactI18nextMock()
  return {
    ...original,
    ...mock,
    useTranslation: (...args: Parameters<typeof mock.useTranslation>) => ({
      ...mock.useTranslation(...args),
      ready: true,
    }),
  }
})

// boundary: Supply docs links without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const preview = {
  target_name: 'Support Assistant',
  preview_id: '5394f0be-51b1-461b-9f15-dfa366df4859',
  log_count: 12,
  row_count: 80,
}
const filters = {
  log_kind: 'conversation' as const,
  start: '2026-11-17T16:00:00.000Z',
  end: '2026-11-25T15:59:59.999999Z',
  end_user_ids: [],
  account_ids: [],
  annotation_status: 'all' as const,
}

const fake = setupFakeApi(() => {
  logsStateCache.clear()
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
          conversationLogExports: {
            latest: { get: () => ({ task: null }) },
            preview: { get: () => ({ counts: { conversation_count: 1, message_count: 2 } }) },
          },
          logDeletions: {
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
  const { trigger, dialog } = await renderConversationLogExport({
    role: 'owner',
    mode: 'advanced-chat',
    timezone: 'Asia/Shanghai',
  })
  await trigger.click()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  return {
    dialog,
    deletion: fake.console.apps.byAppId.logDeletions,
    proceed: dialog.getByRole('button', { name: 'appLog.deletion.deleteLogs' }),
    retry: dialog.getByRole('button', { name: 'common.operation.retry' }),
  }
}

async function selectUnannotated() {
  await page
    .getByRole('dialog', { name: 'appLog.management.title' })
    .getByRole('combobox', { name: 'appLog.filter.annotationStatus' })
    .click()
  await page.getByRole('option', { name: 'appLog.filter.annotation.not_annotated' }).click()
}

// spec: app-log-deletion/confirm-a-specific-application-and-selection
// spec: app-log-deletion/warn-operators-to-download-files-before-deletion
// spec: app-log-deletion/export-and-deletion-overlap
it('confirms the exact name and the previewed Chatflow scope before creating one task', async () => {
  vi.useFakeTimers({ toFake: ['Date'], shouldAdvanceTime: true })
  vi.setSystemTime(new Date('2026-11-24T20:00:00Z'))
  onTestFinished(() => {
    vi.useRealTimers()
  })
  fake.console.apps.byAppId.conversationLogExports.latest.get.mockResolvedValue({
    task: {
      task_id: taskId,
      status: 'processing',
      estimated_rows: 100,
      identity_labels: [],
      filters: {
        start: filters.start,
        end: filters.end,
        keyword: 'invoice',
        annotation_status: 'annotated',
        sort_by: '-created_at',
        end_user_ids: [],
        account_ids: [],
      },
    },
  })
  const { deletion, dialog, proceed } = await openDeletion()
  const counts = /previewConversationCount.*12.*previewMessageCount.*80/
  await expect.element(dialog.getByText(counts)).toBeVisible()
  for (const label of [
    'appLog.deletion.conversationWarning',
    'appLog.deletion.filesWarning',
    'appLog.deletion.exportWarning',
  ]) {
    await expect.element(dialog.getByText(label)).not.toBeInTheDocument()
  }
  expect(deletion.preview.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId },
    body: { filters },
  })
  await proceed.click()
  for (const label of [
    preview.target_name,
    /appLog\.deletion\.estimated.*previewConversationCount.*12.*previewMessageCount.*80/,
    /Asia\/Shanghai/,
    'appLog.filter.identitiesAll',
    'appLog.filter.annotation.all',
    'appLog.deletion.conversationWarning',
    'appLog.deletion.filesWarning',
    'appLog.deletion.exportWarning',
  ]) {
    await expect.element(confirmation.getByText(label, { exact: true })).toBeVisible()
  }
  await expect.element(submit).toBeDisabled()
  await input.fill(`${preview.target_name} `)
  await expect.element(submit).toBeDisabled()
  await input.fill(preview.target_name)
  const pending = hold(deletion.post)
  await submit.click()
  await pending.arrived
  await expect.element(submit).toBeDisabled()
  await userEvent.keyboard('{Enter}')
  pending.release()
  await expect.element(dialog.getByText('appLog.deletion.submitted')).toBeVisible()
  expect(deletion.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId },
    body: { preview_id: preview.preview_id, confirmation_name: preview.target_name },
  })
  await dialog.getByRole('tab', { name: 'common.operation.export' }).click()
  await expect
    .element(dialog.getByRole('group', { name: 'appLog.export.inProgress' }))
    .toBeVisible()
})

// spec: app-log-deletion/require-a-new-preview-after-a-timeout
it('discards counts and confirmation after editing, then requires a successful retry after a timeout', async () => {
  const { deletion, dialog, proceed, retry } = await openDeletion()
  await proceed.click()
  await input.fill(preview.target_name)
  await confirmation.getByRole('button', { name: 'common.operation.cancel' }).click()
  deletion.preview.post.mockResolvedValueOnce({
    ...preview,
    preview_id: null,
    log_count: null,
    row_count: null,
  })
  await selectUnannotated()
  await expect.element(proceed).toBeDisabled()
  await expect.element(dialog.getByText('appLog.deletion.timeout')).toBeVisible()
  await expect
    .element(dialog.getByText(/previewConversationCount.*12.*previewMessageCount.*80/))
    .not.toBeInTheDocument()
  await expect.element(proceed).toBeDisabled()
  await retry.click()
  await proceed.click()
  await expect.element(input).toHaveValue('')
  await expect.element(submit).toBeDisabled()
  await expect
    .element(confirmation.getByText('appLog.filter.annotation.not_annotated'))
    .toBeVisible()
  expect(deletion.preview.post.mock.lastCall?.[0].body.filters).toMatchObject({
    annotation_status: 'not_annotated',
  })
  expect(deletion.post).not.toHaveBeenCalled()
})

it('ignores a late preview from the previous selection', async () => {
  const old = hold(fake.console.apps.byAppId.logDeletions.preview.post)
  const { deletion, dialog, proceed } = await openDeletion()
  await old.arrived
  await expect.element(proceed).toBeDisabled()
  deletion.preview.post.mockResolvedValue({
    ...preview,
    preview_id: null,
    log_count: 0,
    row_count: 0,
  })
  await selectUnannotated()
  await expect.element(dialog.getByText('appLog.deletion.noMatches')).toBeVisible()
  old.release()
  await dialog.getByRole('tab', { name: 'common.operation.export' }).click()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  await expect.element(dialog.getByText('appLog.deletion.noMatches')).toBeVisible()
  await expect.element(proceed).toBeDisabled()
  expect(deletion.post).not.toHaveBeenCalled()
})

it.each([
  ['log_deletion_preview_required', 'appLog.deletion.previewRequired'],
  ['log_deletion_task_in_progress', 'appLog.deletion.inProgress'],
  ['network', 'appLog.deletion.submitFailed'],
])('requires a new preview after a submission error (%s)', async (code, message) => {
  const { deletion, dialog, proceed, retry } = await openDeletion()
  deletion.post.mockRejectedValueOnce(
    code === 'network' ? networkError() : apiError({ status: 409, code, message: 'Conflict' }),
  )
  await proceed.click()
  await input.fill(preview.target_name)
  await submit.click()
  await expect.element(dialog.getByText(message)).toBeVisible()
  await expect.element(proceed).toBeDisabled()
  await retry.click()
  await expect.element(proceed).toBeEnabled()
  expect(deletion.preview.post).toHaveBeenCalledTimes(2)
  expect(deletion.post).toHaveBeenCalledTimes(1)
})
