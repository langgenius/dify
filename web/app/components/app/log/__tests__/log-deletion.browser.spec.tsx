import { page, userEvent } from 'vite-plus/test/browser'
import { toast } from '@/app/notifications'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import { logExportAccountId } from '@/features/log-export/__tests__/test-helpers'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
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
// spec: app-log-deletion/switch-tabs-while-both-tasks-run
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
  const timezoneLabel = /Asia\/Shanghai|common\.language\.timezone/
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
  await expect.element(confirmation.getByText(timezoneLabel)).not.toBeInTheDocument()
  for (const label of [
    preview.target_name,
    /appLog\.deletion\.estimated.*previewConversationCount.*12.*previewMessageCount.*80/,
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
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.queued')
  await expect
    .element(dialog.getByRole('progressbar', { name: 'appLog.deletion.deleteLogs' }))
    .toBeVisible()
  const exportTab = dialog.getByRole('tab', { name: 'common.operation.export' })
  const deleteTab = dialog.getByRole('tab', { name: 'common.operation.delete' })
  const history = dialog.getByRole('button', { name: 'appLog.deletion.history' })
  await expect.element(exportTab).toHaveTextContent('common.operation.export')
  await expect.element(deleteTab).toHaveTextContent('common.operation.delete')
  await expect.element(history).toBeVisible()
  await expect.element(dialog.getByText(timezoneLabel)).not.toBeInTheDocument()
  expect(deletion.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId },
    body: { preview_id: preview.preview_id, confirmation_name: preview.target_name },
  })
  await exportTab.click()
  await expect.element(history).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('button', { name: 'appLog.deletion.stop' }))
    .not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('group', { name: 'appLog.export.inProgress' }))
    .toBeVisible()
  await deleteTab.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.queued')
  expect(deletion.latest.get).toHaveBeenCalledTimes(1)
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

const running = {
  ...deletionTask({ ...filters, annotation_status: 'annotated' }),
  status: 'processing' as const,
  estimated_count: 10,
  deleted_log_count: 2,
  deleted_row_count: 15,
  skipped_count: 3,
}
const stopDialog = page.getByRole('alertdialog', { name: 'appLog.deletion.stopTitle' })
const stopButton = { name: 'appLog.deletion.stop' }

// spec: app-log-deletion/reopen-an-application-with-active-work
it('recovers the existing scope on conflict and stops a queued task without resubmitting', async () => {
  const { deletion, dialog, proceed } = await openDeletion()
  await proceed.click()
  deletion.post.mockRejectedValueOnce(
    apiError({ status: 409, code: 'log_deletion_task_in_progress', message: 'Conflict' }),
  )
  const queued = deletionTask(running.filters)
  deletion.latest.get.mockResolvedValue({ task: queued })
  const poll = hold(deletion.byTaskId.get)
  await input.fill(preview.target_name)
  await submit.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.queued')
  await expect.element(dialog.getByText('appLog.filter.annotated')).toBeVisible()
  await expect.element(proceed).not.toBeInTheDocument()
  await dialog.getByRole('button', stopButton).click()
  await stopDialog.getByRole('button', stopButton).click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.canceled')
  poll.resolve(queued)
  await expect.element(dialog.getByText('appLog.deletion.canceledHint')).toBeVisible()
  expect(deletion.byTaskId.cancel.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId, task_id: queued.task_id },
  })
  expect(deletion.post).toHaveBeenCalledTimes(1)
})

// spec: app-log-deletion/reopen-an-application-with-active-work
it('recovers an accepted submission after a lost response and a fresh visit without resubmitting', async () => {
  const { deletion, dialog, proceed, screen } = await openDeletion()
  await proceed.click()
  const accepted = { ...running, filters }
  deletion.post.mockRejectedValueOnce(networkError())
  deletion.latest.get.mockResolvedValue({ task: accepted })
  deletion.byTaskId.get.mockResolvedValue(accepted)
  await input.fill(preview.target_name)
  await submit.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.processing')
  await screen.unmount()

  const stopping = { ...accepted, cancel_requested: true }
  deletion.latest.get.mockResolvedValue({ task: stopping })
  deletion.byTaskId.get.mockResolvedValue(stopping)
  const reopened = await openDeletion()
  await expect
    .element(reopened.dialog.getByRole('status'))
    .toMatchTextContent('appLog.deletion.stopping')
  await expect.element(reopened.proceed).not.toBeInTheDocument()
  expect(deletion.preview.post).toHaveBeenCalledTimes(1)
  expect(deletion.post).toHaveBeenCalledTimes(1)
})

// spec: app-log-deletion/stop-a-running-deletion
// spec: app-log-deletion/reopen-an-application-with-active-work
it('restores progress, confirms a stop, and shows committed counts until the current batch finishes', async () => {
  const { logDeletions, chatConversations } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  logDeletions.byTaskId.get.mockResolvedValue(running)
  logDeletions.byTaskId.cancel.post.mockResolvedValue({ ...running, cancel_requested: true })
  const { dialog } = await openDeletion()
  const status = dialog.getByRole('status')
  await expect.element(status).toMatchTextContent('appLog.deletion.processing')
  await expect.element(status).toMatchTextContent(/previewConversationCount.*2/)
  await expect.element(status).toMatchTextContent(/previewMessageCount.*15/)
  await expect.element(status).toMatchTextContent(/skipped.*previewConversationCount.*3/)
  await expect.element(status).not.toMatchTextContent('%')
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  const stop = dialog.getByRole('button', stopButton)
  await stop.click()
  await expect.element(stopDialog.getByText('appLog.deletion.stopWarning')).toBeVisible()
  await stopDialog.getByRole('button', { name: 'common.operation.cancel' }).click()
  expect(logDeletions.byTaskId.cancel.post).not.toHaveBeenCalled()
  await stop.click()
  await stopDialog.getByRole('button', stopButton).click()
  await expect.element(status).toMatchTextContent('appLog.deletion.stopping')
  await expect.element(dialog.getByText('appLog.deletion.stoppingHint')).toBeVisible()
  await expect.element(stop).not.toBeInTheDocument()
  chatConversations.get.mockClear()
  logDeletions.byTaskId.get.mockResolvedValue({
    ...running,
    status: 'canceled',
    deleted_row_count: 18,
  })
  await expect.element(status).toMatchTextContent('appLog.deletion.canceled')
  await expect.element(status).toMatchTextContent(/previewMessageCount.*18.*skipped.*3/)
  await expect.poll(() => chatConversations.get.mock.calls.length).toBeGreaterThan(0)
  await expect.element(page.getByText(/appLog.deletion.notificationTitle/)).not.toBeInTheDocument()
})

it('retries failed status reads without creating a second task', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockRejectedValueOnce(networkError()).mockResolvedValue({ task: running })
  logDeletions.byTaskId.get.mockRejectedValueOnce(networkError()).mockResolvedValue(running)
  const { dialog, retry, proceed } = await openDeletion()
  await expect.element(dialog.getByText('appLog.deletion.statusFailed')).toBeVisible()
  await expect.element(proceed).not.toBeInTheDocument()
  await retry.click()
  await expect.poll(() => logDeletions.byTaskId.get.mock.calls.length).toBe(1)
  await retry.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.processing')
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  expect(logDeletions.post).not.toHaveBeenCalled()
})

// spec: app-log-deletion/receive-a-background-result
it.each(['completed', 'failed', 'canceled'] as const)(
  'reports a background %s result and refreshes the log list',
  async (status) => {
    const { logDeletions, chatConversations } = fake.console.apps.byAppId
    logDeletions.latest.get.mockResolvedValue({ task: running })
    onTestFinished(() => toast.dismiss())
    const poll = hold(logDeletions.byTaskId.get)
    const { dialog } = await openDeletion()
    await poll.arrived
    await dialog.getByRole('button', { name: 'common.operation.close', exact: true }).last().click()
    await expect.element(dialog).not.toBeInTheDocument()
    expect(logDeletions.byTaskId.cancel.post).not.toHaveBeenCalled()
    chatConversations.get.mockClear()
    const result = { ...running, status }
    logDeletions.byTaskId.get.mockResolvedValue(result)
    poll.resolve(result)
    await expect
      .element(page.getByText(/appLog.deletion.notificationTitle.*Support Assistant/))
      .toBeVisible()
    await expect
      .element(page.getByText(new RegExp(`appLog.deletion.${status}.*previewMessageCount.*15`)))
      .toBeVisible()
    await expect.poll(() => chatConversations.get.mock.calls.length).toBeGreaterThan(0)
  },
)

// spec: app-log-deletion/receive-a-background-result
it('only resumes background tracking for the original account as Owner of its workspace', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  const poll = hold(logDeletions.byTaskId.get)
  const { dialog, queryClient } = await openDeletion()
  await poll.arrived
  await dialog.getByRole('button', { name: 'common.operation.close', exact: true }).last().click()
  await expect.element(dialog).not.toBeInTheDocument()
  onTestFinished(() => {
    vi.useRealTimers()
    toast.dismiss()
  })
  vi.useFakeTimers({
    toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'],
  })
  // Let a pending read settle outside the workspace, then advance past a poll in each scope.
  seedCurrentWorkspaceQuery(queryClient, { id: '8e7c32af-c590-402b-bf25-75d469852e7a' })
  await vi.advanceTimersByTimeAsync(0)
  poll.resolve(running)
  logDeletions.byTaskId.get.mockResolvedValue({ ...running, status: 'completed' })
  await vi.advanceTimersByTimeAsync(6000)
  expect(logDeletions.byTaskId.get).toHaveBeenCalledTimes(1)

  seedAccountProfileQuery(queryClient, { id: '29be925d-843a-4c7a-af50-b702b2ebc788' })
  seedCurrentWorkspaceQuery(queryClient)
  await vi.advanceTimersByTimeAsync(6000)
  expect(logDeletions.byTaskId.get).toHaveBeenCalledTimes(1)

  seedCurrentWorkspaceQuery(queryClient, { role: 'admin' })
  seedAccountProfileQuery(queryClient, { id: logExportAccountId })
  await vi.advanceTimersByTimeAsync(6000)
  expect(logDeletions.byTaskId.get).toHaveBeenCalledTimes(1)
  vi.useRealTimers()
  seedCurrentWorkspaceQuery(queryClient, { role: 'owner' })
  await expect
    .element(page.getByText(/appLog.deletion.notificationTitle.*Support Assistant/))
    .toBeVisible()
})

// spec: app-log-deletion/inspect-a-partial-failure
it('keeps a partial failure visible and requires a new preview and confirmation on reopen', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  const failed = { ...running, status: 'failed' as const, error_message: 'Deletion interrupted' }
  logDeletions.latest.get
    .mockResolvedValueOnce({ task: running })
    .mockResolvedValue({ task: failed })
  const poll = hold(logDeletions.byTaskId.get)
  const { dialog, trigger, proceed } = await openDeletion()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.processing')
  poll.resolve(failed)
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('Deletion interrupted')
  await expect
    .element(dialog.getByRole('status'))
    .toMatchTextContent(/failed.*previewMessageCount.*15/)
  await expect.element(proceed).not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'common.operation.close', exact: true }).last().click()
  await expect.element(dialog).not.toBeInTheDocument()
  await trigger.click()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  await proceed.click()
  await expect.element(submit).toBeDisabled()
  expect(logDeletions.preview.post).toHaveBeenCalledTimes(1)
  expect(logDeletions.post).not.toHaveBeenCalled()
})

it('rechecks progress after an unsuccessful stop and leaves the running task available', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  logDeletions.byTaskId.get.mockResolvedValue(running)
  logDeletions.byTaskId.cancel.post.mockRejectedValueOnce(networkError())
  const { dialog } = await openDeletion()
  await dialog.getByRole('button', stopButton).click()
  await stopDialog.getByRole('button', stopButton).click()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('appLog.deletion.stopFailed')
  await expect.element(dialog.getByRole('button', stopButton)).toBeEnabled()
  await expect.poll(() => logDeletions.byTaskId.get.mock.calls.length).toBeGreaterThan(1)
  expect(logDeletions.byTaskId.cancel.post).toHaveBeenCalledTimes(1)
})

it('hides the previous scope and stops tracking if the task becomes inaccessible', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  const poll = hold(logDeletions.byTaskId.get)
  const { dialog, proceed } = await openDeletion()
  await expect.element(dialog.getByText('appLog.filter.annotated')).toBeVisible()
  poll.reject(apiError({ status: 403, message: 'Forbidden' }))
  await expect.element(dialog.getByText('appLog.deletion.statusFailed')).toBeVisible()
  await expect.element(dialog.getByText('appLog.filter.annotated')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('button', stopButton)).not.toBeInTheDocument()
  await expect.element(proceed).not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(logDeletions.byTaskId.get).toHaveBeenCalledTimes(1)
  await expect.element(page.getByText(/appLog.deletion.notificationTitle/)).not.toBeInTheDocument()
})
