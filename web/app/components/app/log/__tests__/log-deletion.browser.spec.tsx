import { page, userEvent } from 'vite-plus/test/browser'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import { apiError, hold, networkError } from '@/test/fake-api'
import { filters, preview, setupLogDeletion } from './log-deletion-fixtures'
import { appId, endUserId, renderConversationLogExport, taskId } from './log-export-fixtures'

const { fake, confirmation, input, submit, openDeletion } = setupLogDeletion()

async function selectUnannotated() {
  await page
    .getByRole('dialog', { name: 'appLog.management.title' })
    .getByRole('combobox', { name: 'appLog.filter.annotationStatus' })
    .click()
  await page.getByRole('option', { name: 'appLog.filter.annotation.not_annotated' }).click()
}

// spec: app-log-deletion/preserve-export-access-for-non-owners
it('keeps the export-only dialog for workspace admins', async () => {
  const { screen, trigger, dialog } = await renderConversationLogExport()
  await expect
    .element(screen.getByRole('button', { name: 'appLog.management.title' }))
    .not.toBeInTheDocument()
  await trigger.click()
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeEnabled()
  await expect.element(dialog.getByRole('tablist')).not.toBeInTheDocument()
  expect(fake.console.apps.byAppId.logDeletions.latest.get).not.toHaveBeenCalled()
})

// spec: app-log-deletion/review-the-applicable-filters
it.each(['chat', 'agent-chat', 'completion'] as const)(
  'offers annotation and identity filters for %s deletion',
  async (mode) => {
    const { trigger, dialog } = await renderConversationLogExport({ role: 'owner', mode })
    await trigger.click()
    await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
    await expect
      .element(dialog.getByRole('combobox', { name: 'appLog.filter.annotationStatus' }))
      .toBeEnabled()
    await expect
      .element(dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
      .toBeEnabled()
  },
)

// spec: app-log-deletion/resolve-unsupported-filters-before-preview
it('leaves the keyword on the conversation list when opening Delete', async () => {
  const { screen, trigger, dialog } = await renderConversationLogExport({ role: 'owner' })
  const search = screen.getByRole('searchbox', { name: 'common.operation.search' })
  await search.fill('refund')
  await expect
    .poll(() => fake.console.apps.byAppId.chatConversations.get.mock.lastCall?.[0].query?.keyword)
    .toBe('refund')
  await trigger.click()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  await expect.element(dialog.getByRole('note')).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.filter.annotationStatus' }))
    .toBeEnabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(search).toHaveValue('refund')
})

// spec: app-log-deletion/select-a-bounded-deletion-period
// spec: app-log-deletion/review-the-applicable-filters
it('requires a bounded deletion period and isolates the Chatflow filters until close', async () => {
  const { screen, trigger, dialog } = await renderConversationLogExport({
    role: 'owner',
    mode: 'advanced-chat',
    timezone: 'Asia/Shanghai',
  })
  const { chatConversations, conversationLogExports, logDeletions } = fake.console.apps.byAppId
  const identityLabel = 'appLog.table.header.endUser'
  await screen.getByRole('combobox', { name: identityLabel }).click()
  await page.getByRole('option', { name: /^user-1024 · / }).click()
  await userEvent.keyboard('{Escape}')
  await screen.getByRole('combobox', { name: 'appLog.filter.period.last7days' }).click()
  await page.getByRole('option', { name: 'appLog.filter.period.allTime' }).click()
  await expect.poll(() => chatConversations.get.mock.lastCall?.[0].query?.start).toBeUndefined()

  await trigger.click()
  const period = dialog.getByRole('combobox', { name: 'appLog.filter.timeRange' })
  const annotation = dialog.getByRole('combobox', { name: 'appLog.filter.annotationStatus' })
  const deleteTab = dialog.getByRole('tab', { name: 'common.operation.delete' })
  const deleteButton = dialog.getByRole('button', { name: 'appLog.deletion.deleteLogs' })
  const exportTab = dialog.getByRole('tab', { name: 'common.operation.export' })
  await expect.element(exportTab).toHaveAttribute('aria-selected', 'true')
  await expect.element(period).toHaveTextContent('appLog.filter.period.allTime')
  await deleteTab.click()
  await expect.element(period).toHaveTextContent('appLog.deletion.selectPeriod')
  await expect.element(dialog.getByText(/Asia\/Shanghai/)).not.toBeInTheDocument()
  await expect.element(deleteButton).toBeDisabled()
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  await expect
    .element(dialog.getByRole('combobox', { name: identityLabel }))
    .toHaveTextContent('user-1024')
  await expect
    .element(dialog.getByRole('button', { name: 'appLog.export.submit' }))
    .not.toBeInTheDocument()
  await period.click()
  await expect
    .element(page.getByRole('option', { name: 'appLog.filter.period.allTime' }))
    .not.toBeInTheDocument()
  await page.getByRole('option', { name: 'appLog.filter.period.today' }).click()
  await expect.element(deleteButton).toBeEnabled()
  await annotation.click()
  await page.getByRole('option', { name: 'appLog.filter.annotation.not_annotated' }).click()
  await expect
    .poll(() => logDeletions.preview.post.mock.lastCall?.[0].body.filters)
    .toMatchObject({
      log_kind: 'conversation',
      end_user_ids: [endUserId],
      annotation_status: 'not_annotated',
    })

  await exportTab.click()
  await expect.element(period).toHaveTextContent('appLog.filter.period.allTime')
  await expect.element(annotation).toHaveTextContent('appLog.filter.annotation.all')
  await deleteTab.click()
  await expect.element(period).toHaveTextContent('appLog.filter.period.today')
  await expect.element(annotation).toHaveTextContent('appLog.filter.annotation.not_annotated')
  expect(conversationLogExports.post).not.toHaveBeenCalled()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog).not.toBeInTheDocument()
  await trigger.click()
  await expect.element(exportTab).toHaveAttribute('aria-selected', 'true')
  await deleteTab.click()
  await expect.element(period).toHaveTextContent('appLog.deletion.selectPeriod')
  await expect.element(annotation).toHaveTextContent('appLog.filter.annotation.all')
})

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
  await expect
    .element(dialog.getByRole('heading', { name: 'appLog.management.title' }))
    .toHaveFocus()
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
  ['log_deletion_task_in_progress', 'requestErrors.code.log_deletion_task_in_progress'],
])('requires a new preview after a submission error (%s)', async (code, message) => {
  const { deletion, dialog, proceed, retry } = await openDeletion()
  deletion.post.mockRejectedValueOnce(
    code === 'network' ? networkError() : apiError({ status: 409, code, message: 'Conflict' }),
  )
  await proceed.click()
  await input.fill(preview.target_name)
  await submit.click()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent(message)
  await expect
    .element(dialog.getByRole('heading', { name: 'appLog.management.title' }))
    .toHaveFocus()
  await expect.element(proceed).toBeDisabled()
  await retry.click()
  await expect.element(proceed).toBeEnabled()
  expect(deletion.preview.post).toHaveBeenCalledTimes(2)
  expect(deletion.post).toHaveBeenCalledTimes(1)
})

it('shows loading without a second retry button while rechecking a rejected preview', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.preview.post.mockRejectedValueOnce(networkError())
  const { dialog, retry, proceed } = await openDeletion()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('requestErrors.generic.network')
  const pending = hold(logDeletions.preview.post)
  await retry.click()
  await pending.arrived
  await expect.element(dialog.getByRole('status')).toHaveTextContent('appLog.export.loading')
  await expect.element(retry).not.toBeInTheDocument()
  await expect.element(proceed).toBeDisabled()
  pending.release()
  await expect.element(proceed).toBeEnabled()
  await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  expect(logDeletions.preview.post).toHaveBeenCalledTimes(2)
})

it('waits for a lost response check and recovers a new task that already finished', async () => {
  const { chatConversations, logDeletions } = fake.console.apps.byAppId
  const completed = { ...deletionTask(filters), status: 'completed' as const }
  logDeletions.latest.get.mockResolvedValueOnce({ task: { ...completed, task_id: taskId } })
  const { dialog, proceed, retry } = await openDeletion()
  await proceed.click()
  const check = hold(logDeletions.latest.get)
  logDeletions.post.mockRejectedValueOnce(networkError())
  await input.fill(preview.target_name)
  await submit.click()
  await check.arrived
  await expect.element(submit).toBeDisabled()
  await expect.element(retry).not.toBeInTheDocument()
  await expect.element(dialog.getByText('appLog.deletion.submitFailed')).not.toBeInTheDocument()
  chatConversations.get.mockClear()
  check.resolve({ task: completed })
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.completed')
  await expect.poll(() => chatConversations.get.mock.calls.length).toBe(1)
  expect(logDeletions.byTaskId.get).not.toHaveBeenCalled()
  expect(logDeletions.post).toHaveBeenCalledTimes(1)
})

it('does not recover a terminal task that predates the attempted submission', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({
    task: { ...deletionTask(filters), status: 'completed' },
  })
  logDeletions.post.mockRejectedValueOnce(apiError({ status: 502, message: 'Bad gateway' }))
  const { dialog, proceed } = await openDeletion()
  await proceed.click()
  await input.fill(preview.target_name)
  await submit.click()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('appLog.deletion.submitFailed')
  expect(logDeletions.latest.get).toHaveBeenCalledTimes(2)
  expect(logDeletions.byTaskId.get).not.toHaveBeenCalled()
})

it('keeps a searched identity label when the preview becomes a task', async () => {
  const identity = {
    id: '2f2f1e18-7d83-45ef-8840-7d7c5802595f',
    label: 'customer-42',
    source: 'end-user' as const,
  }
  const { chatConversations, logDeletions } = fake.console.apps.byAppId
  chatConversations.identityOptions.get.mockResolvedValue({ data: [identity] })
  const selected = deletionTask({ ...filters, end_user_ids: [identity.id] })
  logDeletions.post.mockResolvedValue(selected)
  logDeletions.byTaskId.get.mockResolvedValue(selected)
  const { dialog, proceed } = await openDeletion()
  const name = 'appLog.table.header.endUser'
  await dialog.getByRole('combobox', { name }).click()
  const picker = page.getByRole('dialog', { name })
  await picker.getByRole('searchbox', { name: 'common.operation.search' }).fill('42')
  await picker.getByRole('option', { name: /^customer-42 · / }).click()
  await userEvent.keyboard('{Escape}')
  await proceed.click()
  await expect.element(confirmation.getByText(/customer-42/)).toBeVisible()
  await input.fill(preview.target_name)
  await submit.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.queued')
  await expect.element(dialog.getByText(/customer-42/)).toBeVisible()
  await expect.element(dialog.getByText(new RegExp(identity.id))).not.toBeInTheDocument()
})
