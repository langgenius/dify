import { focusManager } from '@tanstack/react-query'
import { v4 } from 'uuid'
import { page } from 'vite-plus/test/browser'
import { appId, taskId } from '@/app/components/app/log/__tests__/log-export-fixtures'
import { logsStateCache } from '@/app/components/app/log/list-query'
import { toast } from '@/app/notifications'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import {
  announceOtherTab,
  createResult,
  createResultNotificationFixture,
  currentScope,
  dialog,
  failedToast,
  notificationsRegion,
  readyToast,
  renderConsole,
  retryId,
  scopeKey,
} from './result-notifications-fixtures'
import {
  captureLogExportDownloads,
  expectedLogExportDownload,
  logExportAccountId,
  mockLogExportDownloadHref,
  useFakeLogExportTimers,
} from './test-helpers'

vi.unmock('react-i18next')

// boundary: Supply the docs URL without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const secondWorkspace = '8e7c32af-c590-402b-bf25-75d469852e7a'
const secondAccount = '29be925d-843a-4c7a-af50-b702b2ebc788'

let fixture: ReturnType<typeof createResultNotificationFixture>
const fake = setupFakeApi(() => {
  logsStateCache.clear()
  fixture = createResultNotificationFixture()
  return fixture.api
})

const resultApi = () => fake.console.workspaces.current.logExports.results
const resultActions = () => resultApi().byExportKind.byTargetId.byTaskId

async function submitFromLogs() {
  await page.getByRole('button', { name: 'Export logs', exact: true }).click()
  await dialog().getByRole('button', { name: 'Export as CSV' }).click()
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
}

function fakePollingClock() {
  vi.useFakeTimers({
    toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'],
  })
}

beforeEach(() => {
  toast.dismiss()
})

afterEach(() => {
  vi.useRealTimers()
  focusManager.setFocused(undefined)
})

it('recovers once on entry, stays idle without active tasks, and recovers again on refocus', async () => {
  const firstRead = hold(resultApi().get)
  await renderConsole()
  await firstRead.arrived
  fakePollingClock()
  firstRead.release()
  await vi.advanceTimersByTimeAsync(0)
  await vi.advanceTimersByTimeAsync(6000)
  expect(resultApi().get).toHaveBeenCalledTimes(1)
  vi.useRealTimers()

  fixture.finish('ready')
  focusManager.setFocused(false)
  focusManager.setFocused(true)
  await expect.element(readyToast()).toBeVisible()
  expect(resultApi().get).toHaveBeenCalledTimes(2)
})

it('keeps polling after the progress dialog closes and the actual Logs page unmounts', async () => {
  captureLogExportDownloads()
  await renderConsole(true)
  await expect.poll(() => resultApi().get.mock.calls.length).toBe(1)
  const activeRead = hold(resultApi().get)
  await submitFromLogs()
  await activeRead.arrived
  await dialog().getByRole('button', { name: 'Close' }).last().click()
  await page.getByRole('button', { name: 'Workspace' }).click()
  await expect.element(page.getByRole('heading', { name: 'Workspace' })).toBeVisible()
  fakePollingClock()
  activeRead.release()
  await vi.advanceTimersByTimeAsync(0)
  await vi.advanceTimersByTimeAsync(0)
  fixture.finish('ready')
  await vi.advanceTimersByTimeAsync(1500)
  await vi.advanceTimersByTimeAsync(0)
  await expect.element(readyToast()).toBeVisible()
  const reads = resultApi().get.mock.calls.length
  await vi.advanceTimersByTimeAsync(6000)
  expect(resultApi().get).toHaveBeenCalledTimes(reads)
})

it('consumes a result shown in the open progress dialog rather than replaying it afterwards', async () => {
  const advance = useFakeLogExportTimers()
  captureLogExportDownloads()
  await renderConsole(true)
  await submitFromLogs()
  fixture.finish('ready')
  await advance()
  await expect.element(dialog().getByText('CSV ready to download.')).toBeVisible()
  await expect.poll(() => resultActions().delete.mock.calls.length).toBe(1)
  await dialog().getByRole('button', { name: 'Close' }).last().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(readyToast()).not.toBeInTheDocument()
  expect(fixture.resultPage(currentScope)).toEqual([])
})

it('reconciles a canceled queued export without ever showing a terminal toast', async () => {
  const advance = useFakeLogExportTimers()
  await renderConsole(true)
  await submitFromLogs()
  await expect.poll(() => resultApi().get.mock.calls.length).toBeGreaterThanOrEqual(2)
  await dialog().getByRole('button', { name: 'Cancel export' }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.poll(() => resultApi().get.mock.calls.length).toBeGreaterThanOrEqual(3)
  const reads = resultApi().get.mock.calls.length
  await advance(6000)
  expect(resultApi().get).toHaveBeenCalledTimes(reads)
  await expect.element(notificationsRegion().getByRole('dialog')).not.toBeInTheDocument()
})

it('does not auto-dismiss a result, but removes it on the actual export expiry without deleting on the server', async () => {
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ expires_at: new Date(Date.now() + 12_000).toISOString() }),
  ])
  const firstRead = hold(resultApi().get)
  await renderConsole()
  await firstRead.arrived
  fakePollingClock()
  firstRead.release()
  await vi.advanceTimersByTimeAsync(0)
  await vi.advanceTimersByTimeAsync(0)
  await expect.element(readyToast()).toBeVisible()
  await vi.advanceTimersByTimeAsync(6000)
  await expect.element(readyToast()).toBeVisible()
  expect(resultApi().get).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(7000)
  await expect.element(readyToast()).not.toBeInTheDocument()
  expect(resultActions().delete).not.toHaveBeenCalled()
})

it('requests a download URL, downloads natively, and syncs across tabs without duplicate delete', async () => {
  const downloads = captureLogExportDownloads()
  fixture.resultsByScope.set(scopeKey(currentScope), [createResult({ kind: 'workflow' })])
  const pending = hold(resultActions().delete)
  await renderConsole()
  await expect.element(readyToast()).toBeVisible()
  await readyToast().getByRole('button', { name: 'Download' }).click()
  await pending.arrived
  expect(
    fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post,
  ).toHaveBeenCalledWith({
    params: { app_id: appId, task_id: taskId },
    query: { workspace_id: TEST_WORKSPACE_ID },
  })
  expect(downloads).toEqual([
    expectedLogExportDownload(mockLogExportDownloadHref('workflow', appId, taskId)),
  ])
  await expect.element(readyToast()).toBeVisible()
  pending.release()
  await expect.element(readyToast()).not.toBeInTheDocument()
  expect(resultActions().delete).toHaveBeenCalledTimes(1)
  expect(fixture.resultPage(currentScope)).toEqual([])
  fixture.finish('failed', retryId)
  announceOtherTab()
  await expect.element(failedToast()).toBeVisible()
  fixture.resultsByScope.set(scopeKey(currentScope), [])
  announceOtherTab()
  await expect.element(failedToast()).not.toBeInTheDocument()
  expect(resultActions().delete).toHaveBeenCalledTimes(1)
})

it('shows an error toast and keeps the notification retryable on transient download-url failure', async () => {
  const downloads = captureLogExportDownloads()
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    fixture.resultsByScope.set(scopeKey(currentScope), [createResult()])
    fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post.mockRejectedValueOnce(
      apiError({ status: 503, message: 'Temporary outage' }),
    )
    await renderConsole()
    await expect.element(readyToast()).toBeVisible()
    const download = readyToast().getByRole('button', { name: 'Download' })
    await download.click()
    await expect.poll(() => errorToast.mock.calls.length).toBe(1)
    expect(downloads).toHaveLength(0)
    expect(resultActions().delete).not.toHaveBeenCalled()
    await expect.element(readyToast()).toBeVisible()
    await expect.element(download).toBeEnabled()

    await download.click()
    await expect.element(readyToast()).not.toBeInTheDocument()
    expect(downloads).toEqual([
      expectedLogExportDownload(mockLogExportDownloadHref('conversation', appId, taskId)),
    ])
    expect(resultActions().delete).toHaveBeenCalledTimes(1)
  } finally {
    errorToast.mockRestore()
  }
})

it('consumes the notification and shows an expired toast when download-url returns 404', async () => {
  const downloads = captureLogExportDownloads()
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    fixture.resultsByScope.set(scopeKey(currentScope), [createResult()])
    fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post.mockRejectedValueOnce(
      apiError({ status: 404, message: 'Expired' }),
    )
    await renderConsole()
    await expect.element(readyToast()).toBeVisible()
    await readyToast().getByRole('button', { name: 'Download' }).click()
    await expect.element(readyToast()).not.toBeInTheDocument()
    expect(downloads).toHaveLength(0)
    expect(errorToast).toHaveBeenCalledWith(
      'This export file has expired or is no longer available.',
    )
    expect(resultActions().delete).toHaveBeenCalledTimes(1)
  } finally {
    errorToast.mockRestore()
  }
})

it('keeps the ready toast retryable without an error toast if consuming it after download fails', async () => {
  const downloads = captureLogExportDownloads()
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const pending = hold(resultActions().delete)
    fixture.resultsByScope.set(scopeKey(currentScope), [createResult()])
    await renderConsole()
    await expect.element(readyToast()).toBeVisible()
    const download = readyToast().getByRole('button', { name: 'Download' })
    await download.click()
    await pending.arrived
    expect(downloads).toHaveLength(1)
    await expect.element(download).toBeDisabled()
    await expect.element(readyToast()).toBeVisible()
    pending.reject(apiError({ status: 503, message: 'Temporary outage' }))
    await expect.element(download).toBeEnabled()
    expect(errorToast).not.toHaveBeenCalled()
    await download.click()
    await expect.element(readyToast()).not.toBeInTheDocument()
    expect(downloads).toHaveLength(2)
  } finally {
    errorToast.mockRestore()
  }
})

it('does not start another download when consumption settles after switching workspaces', async () => {
  const downloads = captureLogExportDownloads()
  const pending = hold(resultActions().delete)
  fixture.resultsByScope.set(scopeKey(currentScope), [createResult()])
  fixture.resultsByScope.set(
    scopeKey({ workspace_id: secondWorkspace, account_id: logExportAccountId }),
    [createResult({ task_id: retryId, app_name: 'Other workspace' })],
  )
  const { queryClient } = await renderConsole()
  await expect.element(readyToast()).toBeVisible()
  await readyToast().getByRole('button', { name: 'Download' }).click()
  expect(await pending.arrived).toEqual({
    params: { export_kind: 'conversation', target_id: appId, task_id: taskId },
    query: currentScope,
  })
  expect(downloads).toHaveLength(1)
  seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'owner' })
  await expect.element(notificationsRegion().getByText(/Other workspace/)).toBeVisible()
  pending.release()
  await expect.poll(() => fixture.resultPage(currentScope)).toEqual([])
  await expect.poll(() => queryClient.isMutating()).toBe(0)
  expect(downloads).toHaveLength(1)
  await expect.element(notificationsRegion().getByText(/Other workspace/)).toBeVisible()
  expect(resultActions().delete).toHaveBeenCalledTimes(1)
})

it('keeps a failed result on retry error and opens progress for a successful retry using its task ID', async () => {
  const advance = useFakeLogExportTimers()
  fixture.resultsByScope.set(scopeKey(currentScope), [createResult({ status: 'failed' })])
  await renderConsole()
  await expect.element(failedToast()).toBeVisible()
  resultActions().post.mockRejectedValueOnce(apiError({ status: 503, message: 'Temporary outage' }))
  await failedToast().getByRole('button', { name: 'Try again' }).click()
  await expect.element(failedToast().getByRole('alert')).toBeVisible()
  await failedToast().getByRole('button', { name: 'Try again' }).click()
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
  await expect.element(failedToast()).not.toBeInTheDocument()
  expect(resultActions().delete).not.toHaveBeenCalled()
  expect(resultActions().post).toHaveBeenLastCalledWith({
    params: { export_kind: 'conversation', target_id: appId, task_id: taskId },
    query: currentScope,
  })
  await dialog().getByRole('button', { name: 'Close' }).last().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  fixture.finish('failed', retryId)
  await advance()
  await expect.element(failedToast()).toBeVisible()
  expect(fixture.resultPage(currentScope)[0]?.task_id).toBe(retryId)
})

it('uses the active account and workspace after switching, and hides results after a role change without deleting on the server', async () => {
  fixture.resultsByScope.set(scopeKey(currentScope), [
    createResult({ app_name: 'Original workspace' }),
  ])
  fixture.resultsByScope.set(
    scopeKey({ workspace_id: secondWorkspace, account_id: logExportAccountId }),
    [createResult({ task_id: retryId, app_name: 'Other workspace' })],
  )
  fixture.resultsByScope.set(
    scopeKey({ workspace_id: secondWorkspace, account_id: secondAccount }),
    [createResult({ task_id: v4(), app_name: 'Other account' })],
  )
  const { queryClient } = await renderConsole()
  await expect.element(notificationsRegion().getByText(/Original workspace/)).toBeVisible()
  seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'owner' })
  await expect.element(notificationsRegion().getByText(/Other workspace/)).toBeVisible()
  await expect
    .element(notificationsRegion().getByText(/Original workspace/))
    .not.toBeInTheDocument()
  seedAccountProfileQuery(queryClient, { id: secondAccount, timezone: 'UTC' })
  await expect.element(notificationsRegion().getByText(/Other account/)).toBeVisible()
  await expect.element(notificationsRegion().getByText(/Other workspace/)).not.toBeInTheDocument()
  seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'editor' })
  await expect.element(notificationsRegion().getByRole('dialog')).not.toBeInTheDocument()
  expect(resultActions().delete).not.toHaveBeenCalled()
})

it('dismisses without resurrecting when the user closes a toast while download-url is pending', async () => {
  const downloads = captureLogExportDownloads()
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const pendingUrl = hold(
      fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post,
    )
    fixture.resultsByScope.set(scopeKey(currentScope), [createResult()])
    const { queryClient } = await renderConsole()
    await expect.element(readyToast()).toBeVisible()
    await readyToast().getByRole('button', { name: 'Download' }).click()
    await pendingUrl.arrived
    const downloadMutation = queryClient
      .getMutationCache()
      .getAll()
      .find((mutation) => mutation.state.status === 'pending')
    expect(downloadMutation).toBeDefined()

    await readyToast().getByRole('button', { name: 'Close notification' }).click()
    await expect.element(readyToast()).not.toBeInTheDocument()
    await expect.poll(() => resultActions().delete.mock.calls.length).toBe(1)

    pendingUrl.reject(apiError({ status: 503, message: 'Temporary outage' }))
    await expect.poll(() => downloadMutation?.state.status).toBe('error')
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(downloads).toHaveLength(0)
    expect(errorToast).not.toHaveBeenCalled()
    await expect.element(readyToast()).not.toBeInTheDocument()
  } finally {
    errorToast.mockRestore()
  }
})

it('ignores a settled download-url request after switching workspaces', async () => {
  const downloads = captureLogExportDownloads()
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  try {
    const pendingUrl = hold(
      fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post,
    )
    fixture.resultsByScope.set(scopeKey(currentScope), [
      createResult({ app_name: 'Original workspace' }),
    ])
    fixture.resultsByScope.set(
      scopeKey({ workspace_id: secondWorkspace, account_id: logExportAccountId }),
      [createResult({ task_id: retryId, app_name: 'Other workspace' })],
    )
    const { queryClient } = await renderConsole()
    await expect.element(readyToast()).toBeVisible()
    await readyToast().getByRole('button', { name: 'Download' }).click()
    await pendingUrl.arrived
    const downloadMutation = queryClient
      .getMutationCache()
      .getAll()
      .find((mutation) => mutation.state.status === 'pending')
    expect(downloadMutation).toBeDefined()

    seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'owner' })
    await expect.element(notificationsRegion().getByText(/Other workspace/)).toBeVisible()

    pendingUrl.release()
    await expect.poll(() => downloadMutation?.state.status).toBe('success')
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(downloads).toHaveLength(0)
    expect(errorToast).not.toHaveBeenCalled()
    expect(resultActions().delete).not.toHaveBeenCalled()
  } finally {
    errorToast.mockRestore()
  }
})
