import type {
  ConversationLogExportLatestTaskResponse,
  ConversationLogExportStatusResponse,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps } from 'react'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'
import { logsStateCache } from '../list-query'

// boundary: Use the English progress and count copy while retaining semantic keys for controls.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createInstance } = await import('i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: copy } = await import('@/i18n/locales/en-US/app-log.json')
  const i18n = createInstance()
  await i18n.init({ lng: 'en-US', keySeparator: false, resources: { 'en-US': { appLog: copy } } })
  const mock = createReactI18nextMock({
    'export.emailNotifyWhenFinished': copy['export.emailNotifyWhenFinished'],
    'export.previewConversationCount': copy['export.previewConversationCount_other'],
    'export.previewRowCount': copy['export.previewRowCount_other'],
    'export.progressEstimatedRows': copy['export.progressEstimatedRows'],
    'export.progressRows': copy['export.progressRows_other'],
  })
  return {
    ...original,
    ...mock,
    Trans: (props: ComponentProps<typeof original.Trans>) => (
      <original.Trans {...props} i18n={i18n} />
    ),
    useTranslation: (...args: Parameters<typeof mock.useTranslation>) => ({
      ...mock.useTranslation(...args),
      ready: true,
    }),
  }
})

// boundary: Supply the docs URL without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const appId = '9c3a7d1e-26e4-4c36-8d49-5e27f8c3a901'
const taskId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e40'
const sampleConversation: ConversationWithSummary = {
  id: 'conversation-1',
  name: 'How do I get a refund?',
  summary: 'How do I get a refund?',
  from_end_user_id: 'e0c627f9-78d3-4dce-86a0-a19e245f465b',
  from_end_user_session_id: 'user-1024',
  from_source: 'api',
  annotated: false,
  status: 'normal',
  message_count: 2,
  created_at: 1794951000,
  updated_at: 1794951120,
}

type TaskOverride = Partial<
  Pick<ConversationLogExportStatusResponse, 'status' | 'progress' | 'email_notification'>
>

const toIsoUtc = (value?: string | null) =>
  value ? new Date(`${value.replace(' ', 'T')}:00Z`).toISOString() : null

let latestTask: ConversationLogExportLatestTaskResponse | null = null
let previewRows = 4
let emailState: ConversationLogExportStatusResponse['email_notification'] = null
let omitEmailNotification = false
let nextStatus: () => TaskOverride = () => ({ status: 'ready' })
let downloadRequests: string[]

beforeEach(() => {
  downloadRequests = []
  const recordDownload = (event: MouseEvent) => {
    const href =
      event.target instanceof Element ? event.target.closest('a')?.getAttribute('href') : null
    if (!href?.startsWith('/log-exports/')) return
    event.preventDefault()
    downloadRequests.push(href)
  }
  document.addEventListener('click', recordDownload, true)
  onTestFinished(() => document.removeEventListener('click', recordDownload, true))
})

const fake = setupFakeApi(() => {
  logsStateCache.clear()
  latestTask = null
  previewRows = 4
  emailState = null
  omitEmailNotification = false
  nextStatus = () => ({ status: 'ready' })
  let taskNumber = 0
  return {
    console: {
      apps: {
        byAppId: {
          annotations: { count: { get: () => ({ count: 0 }) } },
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
            latest: { get: () => ({ task: latestTask }) },
            preview: {
              get: () => ({ counts: { conversation_count: 2, message_count: previewRows } }),
            },
            post: ({ body }) => {
              const id =
                taskNumber++ === 0 ? taskId : `4a89d5a0-6223-4ef6-b388-09f8d38d0e4${taskNumber}`
              latestTask = {
                task_id: id,
                status: 'pending',
                estimated_rows: body.estimated_rows ?? null,
                identity_labels: body.identity_labels ?? [],
                filters: {
                  start: toIsoUtc(body.start),
                  end: toIsoUtc(body.end),
                  keyword: null,
                  annotation_status: body.annotation_status ?? 'all',
                  sort_by: body.sort_by ?? '-created_at',
                  end_user_ids: body.end_user_ids ?? [],
                  account_ids: body.account_ids ?? [],
                },
              }
              return { task_id: id, status: 'pending', estimated_rows: latestTask.estimated_rows }
            },
            byTaskId: {
              get: ({ params }) => {
                const override = nextStatus()
                const status = override.status ?? latestTask?.status ?? 'ready'
                const progress = override.progress ?? latestTask?.progress ?? null
                if (latestTask && latestTask.task_id === params.task_id)
                  latestTask = { ...latestTask, status, progress }
                return {
                  task_id: params.task_id,
                  status,
                  estimated_rows: latestTask?.estimated_rows ?? null,
                  progress,
                  ...(omitEmailNotification
                    ? {}
                    : { email_notification: override.email_notification ?? emailState }),
                }
              },
              put: ({ body }) => {
                emailState = body.enabled ? 'waiting' : 'off'
                return { email_notification: emailState }
              },
              cancel: {
                post: ({ params }) => {
                  if (latestTask && latestTask.task_id === params.task_id)
                    latestTask = { ...latestTask, status: 'canceled' }
                  return {
                    task_id: params.task_id,
                    status: 'canceled',
                    estimated_rows: latestTask?.estimated_rows ?? null,
                  }
                },
              },
            },
          },
        },
      },
    },
  }
})

async function renderLogs({ isEmailSetup = false }: { isEmailSetup?: boolean } = {}) {
  if (isEmailSetup && emailState == null && !omitEmailNotification) emailState = 'off'
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone: 'UTC' },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: 'COMMUNITY', is_email_setup: isEmailSetup },
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const screen = await render(
    <ConsoleProvider>
      <UrlState>
        <Logs
          appDetail={createAppDetailFixture({ id: appId, mode: 'chat', name: 'Support Assistant' })}
        />
      </UrlState>
    </ConsoleProvider>,
  )
  const trigger = screen.getByRole('button', { name: 'appLog.export.title' })
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const lastExport = dialog.getByRole('group', { name: 'appLog.export.last' })
  await expect.element(trigger).toBeEnabled()
  return { screen, trigger, dialog, lastExport }
}

async function renderNotifications() {
  onTestFinished(() => toast.dismiss())
  await render(<AppToaster timeout={0} />)
}

const progressDialog = page.getByRole('dialog', { name: 'appLog.export.title' })
const progressBar = progressDialog.getByRole('progressbar', { name: 'appLog.export.title' })
const progressStatus = progressDialog.getByRole('status')
const progressClose = progressDialog.getByRole('button', { name: 'common.operation.close' }).last()
const progressDownload = progressDialog.getByRole('link', { name: 'try downloading it again' })
const cancelExport = progressDialog.getByRole('button', { name: 'appLog.export.cancel' })
const canceledToast = page.getByRole('dialog', { name: 'appLog.export.canceled' })
const emailWhenFinishedCheckbox = progressDialog.getByRole('checkbox', {
  name: 'Email me the download link when finished',
  exact: true,
})

it('can reopen and cancel a queued export, then submit another one', async () => {
  await renderNotifications()
  nextStatus = () => ({ status: 'pending' })
  const { trigger, dialog, lastExport } = await renderLogs()
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })

  await trigger.click()
  await submit.click()
  await expect.element(progressStatus).toHaveTextContent('appLog.export.progressQueued')
  await expect
    .element(progressDialog.getByRole('heading', { name: 'appLog.export.title' }))
    .toHaveFocus()
  await progressClose.click()

  await trigger.click()
  await expect.element(lastExport.getByText('appLog.export.progressQueued')).toBeVisible()
  await lastExport.getByRole('button', { name: 'appLog.export.viewProgress' }).click()
  await cancelExport.click()
  await expect.element(progressDialog).not.toBeInTheDocument()
  await expect.element(canceledToast).toBeVisible()
  await expect.element(canceledToast).toHaveAttribute('data-type', 'success')
  await expect.element(trigger).toHaveFocus()
  expect(byTaskId.cancel.post.mock.calls.map(([{ params }]) => params.task_id)).toEqual([taskId])

  await trigger.click()
  await expect.element(lastExport.getByText('appLog.export.canceled')).toBeVisible()
  await submit.click()
  await expect.element(progressDialog.getByText('appLog.export.progressQueued')).toBeVisible()
  await expect
    .poll(() => byTaskId.get.mock.calls.some(([{ params }]) => params.task_id !== taskId))
    .toBe(true)
})

it('reports successful cancellation after the user closes the progress dialog', async () => {
  await renderNotifications()
  nextStatus = () => ({ status: 'pending' })
  const { trigger, dialog } = await renderLogs()
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  const cancelHold = hold(byTaskId.cancel.post)
  await cancelExport.click()
  await cancelHold.arrived

  await progressClose.click()
  await expect.element(progressDialog).not.toBeInTheDocument()
  await expect.element(canceledToast).not.toBeInTheDocument()

  cancelHold.release()
  await expect.element(canceledToast).toBeVisible()
})

it('shows the running export when the worker starts before cancellation', async () => {
  await renderNotifications()
  let status: ConversationLogExportStatusResponse['status'] = 'pending'
  nextStatus = () => ({ status })
  const { trigger, dialog } = await renderLogs()
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  byTaskId.cancel.post.mockImplementationOnce(() => {
    status = 'processing'
    throw apiError({
      status: 409,
      code: 'log_export_task_not_cancelable',
      message: 'Export already started.',
    })
  })
  await cancelExport.click()
  await expect.element(progressDialog.getByText('appLog.export.progressPreparing')).toBeVisible()
  await expect.element(cancelExport).not.toBeInTheDocument()
  await expect.element(progressDialog.getByRole('alert')).not.toBeInTheDocument()
  await expect.element(canceledToast).not.toBeInTheDocument()
})

it('shows an error alert when canceling a queued export fails', async () => {
  await renderNotifications()
  nextStatus = () => ({ status: 'pending' })
  const { trigger, dialog } = await renderLogs()
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  byTaskId.cancel.post.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Internal error' })
  })
  await cancelExport.click()
  await expect
    .element(progressDialog.getByRole('alert'))
    .toHaveTextContent('appLog.export.cancelFailed')
  await expect.element(cancelExport).toBeEnabled()
  await expect.element(canceledToast).not.toBeInTheDocument()
})

it('lets the user retry when polling export progress fails', async () => {
  const { trigger, dialog } = await renderLogs()
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  const serverError = () => {
    throw apiError({ status: 500, message: 'Internal error' })
  }
  byTaskId.get.mockImplementationOnce(serverError).mockImplementationOnce(serverError)

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect
    .element(progressDialog.getByRole('alert'))
    .toHaveTextContent('appLog.export.statusFailed')
  await progressDialog.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(progressDialog.getByRole('alert')).not.toBeInTheDocument()
  await expect.element(progressDownload).toBeVisible()
})

it('opens task progress after creating an export and resumes polling it when reopened', async () => {
  previewRows = 300
  let current: TaskOverride = { status: 'processing', progress: null }
  nextStatus = () => current
  const { screen, trigger, dialog } = await renderLogs()
  const { byTaskId, post } = fake.console.apps.byAppId.conversationLogExports

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressDialog.getByText('appLog.export.progressPreparing')).toBeVisible()
  await expect.element(emailWhenFinishedCheckbox).not.toBeInTheDocument()
  expect(post.mock.calls[0]?.[0].body.estimated_rows).toBe(300)

  current = { status: 'processing', progress: { stage: 'writing', rows_written: 125 } }
  await expect.element(progressBar).toHaveAttribute('aria-valuenow', '41')
  await expect.element(progressBar).toHaveAttribute('aria-valuetext', '125 of 300 estimated rows')

  current = { status: 'processing', progress: { stage: 'writing', rows_written: 225 } }
  await expect.element(progressBar).toHaveAttribute('aria-valuenow', '75')
  await progressClose.click()
  await expect.element(progressDialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()

  await screen.unmount()
  const reopened = await renderLogs()
  await reopened.trigger.click()
  await reopened.lastExport.getByRole('button', { name: 'appLog.export.viewProgress' }).click()
  await expect.element(progressBar).toHaveAttribute('aria-valuenow', '75')

  current = { status: 'processing', progress: { stage: 'uploading', rows_written: 350 } }
  await expect.element(progressDialog.getByText('appLog.export.progressUploading')).toBeVisible()
  await expect.element(progressBar).toHaveAttribute('aria-valuenow', '99')

  current = { ...current, status: 'ready' }
  await expect.element(progressDownload).toBeVisible()
  await expect.element(progressBar).toHaveAttribute('aria-valuenow', '100')
  await expect
    .element(progressDownload)
    .toHaveAttribute('href', `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${taskId}`)
  expect(new Set(byTaskId.get.mock.calls.map(([{ params }]) => params.task_id))).toEqual(
    new Set([taskId]),
  )
})

it('downloads once while email status is still polling and lets the user download again', async () => {
  let status: ConversationLogExportStatusResponse['status'] = 'processing'
  let notification: ConversationLogExportStatusResponse['email_notification'] = 'waiting'
  nextStatus = () => ({
    status,
    ...(status === 'ready' ? { email_notification: notification } : {}),
  })
  const { trigger, dialog } = await renderLogs({ isEmailSetup: true })
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports

  await trigger.click()
  const initialStatus = hold(byTaskId.get)
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await initialStatus.arrived
  await expect.element(emailWhenFinishedCheckbox).toBeDisabled()
  initialStatus.release()

  await expect.element(emailWhenFinishedCheckbox).toBeEnabled()
  await expect.element(emailWhenFinishedCheckbox).not.toBeChecked()
  await emailWhenFinishedCheckbox.click()
  await expect.element(emailWhenFinishedCheckbox).toBeChecked()
  await emailWhenFinishedCheckbox.click()
  await expect.element(emailWhenFinishedCheckbox).not.toBeChecked()
  await emailWhenFinishedCheckbox.click()
  await expect.element(emailWhenFinishedCheckbox).toBeChecked()

  status = 'ready'
  await expect.element(progressDownload).toBeVisible()
  const href = `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${taskId}`
  await expect.poll(() => downloadRequests).toEqual([href])
  await expect.element(progressDownload).toHaveAttribute('href', href)
  await expect.element(emailWhenFinishedCheckbox).not.toBeInTheDocument()
  notification = 'queued'
  await expect.element(progressDialog.getByText('appLog.export.emailQueued')).toBeVisible()
  expect(downloadRequests).toEqual([href])
  await progressDownload.click()
  expect(downloadRequests).toEqual([href, href])
  expect(
    byTaskId.put.mock.calls.map(([{ params, body }]) => ({ taskId: params.task_id, ...body })),
  ).toEqual([
    { taskId, enabled: true },
    { taskId, enabled: false },
    { taskId, enabled: true },
  ])
})

it('lets the user retry opting in to email before the export completes', async () => {
  nextStatus = () => ({ status: 'processing' })
  const { trigger, dialog } = await renderLogs({ isEmailSetup: true })
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  byTaskId.put.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Email toggle failed' })
  })
  await emailWhenFinishedCheckbox.click()
  await expect
    .element(progressDialog.getByRole('alert'))
    .toHaveTextContent('appLog.export.emailUpdateFailed')
  await expect.element(emailWhenFinishedCheckbox).toBeEnabled()
  await expect.element(emailWhenFinishedCheckbox).not.toBeChecked()

  await emailWhenFinishedCheckbox.click()
  await expect.element(emailWhenFinishedCheckbox).toBeChecked()
  await expect.element(progressDialog.getByRole('alert')).not.toBeInTheDocument()
})

it('hides email when the status response omits the per-export preference', async () => {
  omitEmailNotification = true
  nextStatus = () => ({ status: 'processing' })
  const { trigger, dialog } = await renderLogs({ isEmailSetup: true })
  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressDialog.getByText('appLog.export.progressPreparing')).toBeVisible()
  await expect.element(emailWhenFinishedCheckbox).not.toBeInTheDocument()
})

it('offers the CSV download without an email action after an export completes', async () => {
  const { trigger, dialog } = await renderLogs({ isEmailSetup: true })
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressDownload).toBeVisible()
  await expect.element(emailWhenFinishedCheckbox).not.toBeInTheDocument()
  expect(byTaskId.put).not.toHaveBeenCalled()
})

it('allows an export after preview fails and shows indeterminate progress with the rows written', async () => {
  nextStatus = () => ({ status: 'processing', progress: { stage: 'writing', rows_written: 1250 } })
  const { trigger, dialog } = await renderLogs()
  const { preview, post } = fake.console.apps.byAppId.conversationLogExports
  preview.get.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Preview unavailable' })
  })

  await trigger.click()
  await expect
    .element(dialog.getByRole('status'))
    .toHaveTextContent('appLog.export.previewUnavailable')
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressDialog.getByText(/1,250 rows written/)).toBeVisible()
  expect(post.mock.calls[0]?.[0].body).not.toHaveProperty('estimated_rows')
  await expect.element(progressBar).not.toHaveAttribute('aria-valuenow')
  await expect.element(progressBar).toHaveAttribute('aria-valuetext', '1,250 rows written')
})

it('stops polling a ready export after the 10s email grace window', async () => {
  nextStatus = () => ({ status: 'ready', email_notification: 'waiting' })
  const { trigger, dialog } = await renderLogs({ isEmailSetup: true })
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  const firstPoll = hold(byTaskId.get)

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await firstPoll.arrived

  onTestFinished(() => {
    vi.useRealTimers()
  })
  vi.useFakeTimers({
    toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'],
  })
  firstPoll.release()
  await vi.advanceTimersByTimeAsync(0)
  await vi.advanceTimersByTimeAsync(0)
  expect(byTaskId.get).toHaveBeenCalledTimes(1)

  // First 1.5s tick triggers poll #2; 6 more ticks reach t=10.5s where the 10s deadline stops polling.
  await vi.advanceTimersByTimeAsync(1_500)
  expect(byTaskId.get).toHaveBeenCalledTimes(2)
  await vi.advanceTimersByTimeAsync(9_000)
  expect(byTaskId.get).toHaveBeenCalledTimes(8)

  await vi.advanceTimersByTimeAsync(20_000)
  expect(byTaskId.get).toHaveBeenCalledTimes(8)
  vi.useRealTimers()
  await expect.element(progressDownload).toBeVisible()
})
