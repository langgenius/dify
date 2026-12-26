import { page } from 'vite-plus/test/browser'
import { toast } from '@/app/notifications'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import { logExportAccountId } from '@/features/log-export/__tests__/test-helpers'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { apiError, hold, networkError } from '@/test/fake-api'
import { filters, preview, setupLogDeletion } from './log-deletion-fixtures'
import { appId, renderConversationLogExport } from './log-export-fixtures'

const { fake, input, submit, openDeletion } = setupLogDeletion()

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

// spec: app-log-deletion/export-and-deletion-overlap
it('can start an export while a deletion is queued', async () => {
  const { logDeletions, conversationLogExports } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: deletionTask(filters) })
  const { trigger, dialog } = await renderConversationLogExport({ role: 'owner' })
  await trigger.click()
  const deleteTab = dialog.getByRole('tab', { name: 'common.operation.delete' })
  await deleteTab.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.queued')
  await dialog.getByRole('tab', { name: 'common.operation.export' }).click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('appLog.export.progressQueued')
  await deleteTab.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.queued')
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  expect(conversationLogExports.post).toHaveBeenCalledTimes(1)
})

it('keeps a queued export available when the owner edits the deletion range', async () => {
  const { trigger, dialog } = await renderConversationLogExport({ role: 'owner' })
  const { conversationLogExports } = fake.console.apps.byAppId
  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  const queued = dialog.getByRole('status')
  await expect.element(queued).toHaveTextContent('appLog.export.progressQueued')
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  const exportTab = dialog.getByRole('tab', { name: 'common.operation.export' })
  await expect.element(exportTab).toHaveTextContent('common.operation.export')
  await expect
    .element(dialog.getByRole('button', { name: 'appLog.export.cancel' }))
    .not.toBeInTheDocument()
  await dialog.getByRole('combobox', { name: 'appLog.filter.timeRange' }).click()
  await page.getByRole('option', { name: 'appLog.filter.period.today' }).click()
  await exportTab.click()
  await expect.element(queued).toHaveTextContent('appLog.export.progressQueued')
  expect(conversationLogExports.post).toHaveBeenCalledTimes(1)
  expect(conversationLogExports.byTaskId.cancel.post).not.toHaveBeenCalled()
})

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
  await emulateReducedMotion(false)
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
  await expect.element(stop).toHaveFocus()
  expect(logDeletions.byTaskId.cancel.post).not.toHaveBeenCalled()
  await stop.click()
  await stopDialog.getByRole('button', stopButton).click()
  await expect.element(status).toMatchTextContent('appLog.deletion.stopping')
  await expect.element(dialog.getByText('appLog.deletion.stoppingHint')).toBeVisible()
  await expect.element(stop).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('button', { name: 'common.operation.close', exact: true }).last())
    .toHaveFocus()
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
  await expect.element(dialog.getByText('requestErrors.generic.network')).toBeVisible()
  await expect.element(proceed).not.toBeInTheDocument()
  await retry.click()
  await expect.poll(() => logDeletions.byTaskId.get.mock.calls.length).toBe(1)
  await retry.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.processing')
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  expect(logDeletions.post).not.toHaveBeenCalled()
})

it('retries a transient status error once without hiding the running task', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  logDeletions.byTaskId.get.mockRejectedValueOnce(apiError({ status: 503, message: 'Unavailable' }))
  const retry = hold(logDeletions.byTaskId.get)
  const { dialog } = await openDeletion()
  await retry.arrived
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.processing')
  retry.resolve({ ...running, status: 'completed' })
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.completed')
  expect(logDeletions.byTaskId.get).toHaveBeenCalledTimes(2)
})

it('keeps visible results quiet when the app name changes during and after deletion', async () => {
  const { logDeletions, chatConversations } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  const poll = hold(logDeletions.byTaskId.get)
  const { trigger, dialog, renameApp } = await renderConversationLogExport({ role: 'owner' })
  await trigger.click()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  await poll.arrived
  await renameApp('New name')
  await expect.element(dialog.getByText('New name')).toBeVisible()
  chatConversations.get.mockClear()
  poll.resolve({ ...running, status: 'completed' })
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.completed')
  await expect.poll(() => chatConversations.get.mock.calls.length).toBe(1)
  await renameApp('Final name')
  await expect.element(dialog.getByText('Final name')).toBeVisible()
  await expect.element(page.getByText(/appLog.deletion.notificationTitle/)).not.toBeInTheDocument()
  expect(chatConversations.get).toHaveBeenCalledTimes(1)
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

it.each([
  [networkError(), 'requestErrors.generic.network'],
  [
    apiError({ status: 409, code: 'log_deletion_task_not_cancelable', message: 'Task finished' }),
    'requestErrors.code.log_deletion_task_not_cancelable',
  ],
] as const)('rechecks progress and explains an unsuccessful stop (%s)', async (error, message) => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: running })
  logDeletions.byTaskId.get.mockResolvedValue(running)
  logDeletions.byTaskId.cancel.post.mockRejectedValueOnce(error)
  const { dialog } = await openDeletion()
  await dialog.getByRole('button', stopButton).click()
  await stopDialog.getByRole('button', stopButton).click()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent(message)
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
  poll.reject(apiError({ status: 404, code: 'log_deletion_task_not_found', message: 'Not found' }))
  await expect
    .element(dialog.getByRole('alert'))
    .toHaveTextContent('requestErrors.code.log_deletion_task_not_found')
  await expect.element(dialog.getByText('appLog.filter.annotated')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('button', stopButton)).not.toBeInTheDocument()
  await expect.element(proceed).not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  expect(logDeletions.byTaskId.get).toHaveBeenCalledTimes(1)
  await expect.element(page.getByText(/appLog.deletion.notificationTitle/)).not.toBeInTheDocument()
})
