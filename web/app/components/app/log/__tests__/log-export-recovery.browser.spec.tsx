import type {
  ConversationLogExportLatestTaskResponse,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps } from 'react'
import { focusManager } from '@tanstack/react-query'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'
import { logsStateCache } from '../list-query'

// boundary: Use English copy for interpolated expiration and search strings while keeping semantic keys for controls.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createInstance } = await import('i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: copy } = await import('@/i18n/locales/en-US/app-log.json')
  const i18n = createInstance()
  await i18n.init({ lng: 'en-US', keySeparator: false, resources: { 'en-US': { appLog: copy } } })
  const mock = createReactI18nextMock({
    'export.expiresAt': copy['export.expiresAt'],
    'export.lastRange': copy['export.lastRange'],
    'export.lastSearch': copy['export.lastSearch'],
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
const previousTaskId = '06a9fd48-a384-49d0-94db-df3de889fb53'
const endUserId = 'e0c627f9-78d3-4dce-86a0-a19e245f465b'

const sampleConversation: ConversationWithSummary = {
  id: 'conversation-1',
  name: 'How do I get a refund?',
  summary: 'How do I get a refund?',
  from_end_user_id: endUserId,
  from_end_user_session_id: 'user-1024',
  from_source: 'api',
  annotated: false,
  status: 'normal',
  message_count: 2,
  created_at: 1794951000,
  updated_at: 1794951120,
}

const toIsoUtc = (value?: string | null) =>
  value ? new Date(`${value.replace(' ', 'T')}:00Z`).toISOString() : null

let latestTask: ConversationLogExportLatestTaskResponse | null = null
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

function createLatestTask(
  overrides: Partial<ConversationLogExportLatestTaskResponse> = {},
): ConversationLogExportLatestTaskResponse {
  return {
    task_id: previousTaskId,
    status: 'ready',
    estimated_rows: 4,
    expires_at: null,
    identity_labels: [{ id: endUserId, label: 'user-1024', source: 'end-user' }],
    filters: {
      start: '2026-11-18T00:00:00.000Z',
      end: '2026-11-25T23:59:00.000Z',
      keyword: 'invoice',
      annotation_status: 'annotated',
      sort_by: '-created_at',
      end_user_ids: [endUserId],
      account_ids: [],
    },
    ...overrides,
  }
}

const fake = setupFakeApi(() => {
  logsStateCache.clear()
  latestTask = null
  let taskNumber = 0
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
            latest: { get: () => ({ task: latestTask }) },
            preview: { get: () => ({ counts: { conversation_count: 2, message_count: 4 } }) },
            post: ({ body }) => {
              const id =
                taskNumber++ === 0 ? taskId : `4a89d5a0-6223-4ef6-b388-09f8d38d0e4${taskNumber}`
              latestTask = createLatestTask({
                task_id: id,
                status: 'pending',
                estimated_rows: body.estimated_rows ?? null,
                identity_labels: body.identity_labels ?? [],
              })
              return {
                task_id: id,
                status: 'pending',
                estimated_rows: latestTask.estimated_rows,
              }
            },
            byTaskId: {
              get: ({ params }) => {
                if (latestTask && latestTask.task_id === params.task_id)
                  latestTask = { ...latestTask, status: 'ready' }
                return {
                  task_id: params.task_id,
                  status: 'ready',
                  estimated_rows: latestTask?.estimated_rows ?? null,
                }
              },
            },
          },
        },
      },
    },
  }
})

async function renderLogs({
  timezone = 'UTC',
  isEmailSetup = false,
}: { timezone?: string; isEmailSetup?: boolean } = {}) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone },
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

it('updates active export progress in the form and offers Download when ready', async () => {
  const expiresAt = '2026-12-02T18:45:00Z'
  const expectedExpiry = new Intl.DateTimeFormat('en-US', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Asia/Shanghai',
  }).format(new Date(expiresAt))
  latestTask = createLatestTask({
    status: 'processing',
    estimated_rows: 100,
    progress: { stage: 'writing', rows_written: 35 },
    expires_at: expiresAt,
  })

  const { trigger, dialog, lastExport } = await renderLogs({ timezone: 'Asia/Shanghai' })
  const { conversationLogExports } = fake.console.apps.byAppId
  await trigger.click()

  const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })
  await expect
    .element(lastExport.getByRole('button', { name: 'appLog.export.viewProgress' }))
    .toBeVisible()
  const nextPoll = hold(conversationLogExports.latest.get)
  const progress = lastExport.getByRole('progressbar', { name: 'appLog.export.title' })
  await expect.element(submit).toBeDisabled()
  await expect.element(lastExport.getByText('appLog.export.inProgress')).toBeVisible()
  await expect.element(lastExport.getByText(/^35%/)).toBeVisible()
  await expect.element(progress).toHaveAttribute('aria-valuenow', '35')
  await expect.element(lastExport.getByRole('status')).not.toBeInTheDocument()
  await expect.element(lastExport.getByText(/^Expires /)).not.toBeInTheDocument()

  await nextPoll.arrived
  const readyPoll = hold(conversationLogExports.latest.get)
  latestTask = { ...latestTask, progress: { stage: 'writing', rows_written: 70 } }
  nextPoll.resolve({ task: latestTask })
  await expect.element(lastExport.getByText(/^70%/)).toBeVisible()
  await expect.element(progress).toHaveAttribute('aria-valuenow', '70')
  await expect.element(submit).toBeDisabled()

  await readyPoll.arrived
  latestTask = {
    ...latestTask,
    status: 'ready',
    progress: { stage: 'uploading', rows_written: 86 },
  }
  readyPoll.resolve({ task: latestTask })

  const download = lastExport.getByRole('link', { name: 'common.operation.download' })
  await expect.element(download).toBeVisible()
  await expect.element(progress).not.toBeInTheDocument()
  await expect
    .element(download)
    .toHaveAttribute(
      'href',
      `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${previousTaskId}`,
    )
  await expect
    .element(lastExport.getByText('appLog.export.previewRowCount:{"count":86}', { exact: false }))
    .toBeVisible()
  await expect
    .element(lastExport.getByText(`Expires ${expectedExpiry}`, { exact: false }))
    .toBeVisible()
  await expect.element(lastExport.getByText(/invoice/)).toBeVisible()
  await expect.element(lastExport.getByText(/appLog\.export\.annotated/)).toBeVisible()
  await expect.element(lastExport.getByText('user-1024', { exact: true })).toBeVisible()

  await dialog.getByRole('combobox', { name: 'appLog.export.timeRange' }).click()
  await page.getByRole('option', { name: 'appLog.filter.period.allTime' }).click()
  await expect.element(submit).toBeEnabled()
  expect(conversationLogExports.post).not.toHaveBeenCalled()
})

it('waits for both status and count refreshes when reopening with cached export data', async () => {
  const { trigger, dialog } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId
  const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })

  await trigger.click()
  await expect.element(submit).toBeEnabled()
  await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()

  const latestHold = hold(conversationLogExports.latest.get)
  const previewHold = hold(conversationLogExports.preview.get)
  await trigger.click()
  await latestHold.arrived
  await expect.element(submit).toBeDisabled()

  latestHold.release()
  await previewHold.arrived
  await expect.element(submit).toBeDisabled()

  previewHold.release()
  await expect.element(submit).toBeEnabled()
  expect(conversationLogExports.post).not.toHaveBeenCalled()
})

it.each(['response-lost', 'active-export'] as const)(
  'recovers an existing export after a %s submission failure',
  async (failure) => {
    const { trigger, dialog, lastExport } = await renderLogs()
    const { conversationLogExports } = fake.console.apps.byAppId
    await trigger.click()
    const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })
    await expect.element(submit).toBeEnabled()

    conversationLogExports.post.mockImplementationOnce(({ body }) => {
      latestTask = createLatestTask({
        task_id: taskId,
        status: 'processing',
        filters: {
          start: toIsoUtc(body.start),
          end: toIsoUtc(body.end),
          keyword: null,
          annotation_status: body.annotation_status ?? 'all',
          sort_by: body.sort_by ?? '-created_at',
          end_user_ids: body.end_user_ids ?? [],
          account_ids: body.account_ids ?? [],
        },
      })
      if (failure === 'response-lost') throw networkError()
      throw apiError({
        status: 429,
        code: 'log_export_limit_reached',
        message: 'An export is already in progress.',
      })
    })
    await submit.click()
    await expect.element(lastExport.getByText(/appLog\.export\.progressPreparing/)).toBeVisible()
    const nextPoll = hold(conversationLogExports.latest.get)
    await expect.element(submit).toBeDisabled()
    await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()

    await nextPoll.arrived
    latestTask = { ...latestTask!, status: 'ready' }
    nextPoll.resolve({ task: latestTask })
    await expect
      .element(lastExport.getByRole('link', { name: 'common.operation.download' }))
      .toBeVisible()
    await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  },
)

it('keeps a passthrough create error visible when a prior completed export exists', async () => {
  latestTask = createLatestTask({ status: 'ready' })
  const { trigger, dialog, lastExport } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId
  await trigger.click()
  const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })
  await expect.element(submit).toBeEnabled()

  conversationLogExports.post.mockImplementationOnce(() => {
    throw apiError({
      status: 429,
      code: 'log_export_limit_reached',
      message: 'Export limit reached for this workspace.',
    })
  })
  await submit.click()
  const alert = dialog.getByRole('alert')
  await expect.element(alert).toHaveTextContent('Export limit reached for this workspace.')
  const timeRange = dialog.getByRole('combobox', { name: 'appLog.export.timeRange' })
  expect(alert.element().getBoundingClientRect().bottom).toBeLessThanOrEqual(
    timeRange.element().getBoundingClientRect().top,
  )
  await expect
    .element(lastExport.getByRole('link', { name: 'common.operation.download' }))
    .toBeVisible()
})

it('lets the user retry when checking the latest export status fails', async () => {
  const { trigger, dialog } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId
  conversationLogExports.latest.get
    .mockImplementationOnce(() => {
      throw apiError({ status: 500, message: 'Internal error' })
    })
    .mockImplementationOnce(() => {
      throw apiError({ status: 500, message: 'Internal error' })
    })

  await trigger.click()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('appLog.export.statusFailed')
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.export.timeRange' }))
    .toBeDisabled()

  await dialog.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeEnabled()
})

it('offers a status retry when polling an active export fails', async () => {
  latestTask = createLatestTask({ status: 'processing' })
  const { trigger, dialog, lastExport } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId

  await trigger.click()
  await expect
    .element(lastExport.getByRole('button', { name: 'appLog.export.viewProgress' }))
    .toBeVisible()
  conversationLogExports.latest.get
    .mockImplementationOnce(() => {
      throw apiError({ status: 500, message: 'Internal error' })
    })
    .mockImplementationOnce(() => {
      throw apiError({ status: 500, message: 'Internal error' })
    })

  await expect.element(dialog.getByRole('alert')).toHaveTextContent('appLog.export.statusFailed')
  latestTask = createLatestTask({ status: 'ready' })
  await dialog.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect
    .element(lastExport.getByRole('link', { name: 'common.operation.download' }))
    .toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeEnabled()
})

it('reopens a finished export without automatically downloading after progress was closed', async () => {
  latestTask = createLatestTask({ status: 'processing' })
  const { trigger, dialog, lastExport } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId

  await trigger.click()
  const viewProgress = lastExport.getByRole('button', { name: 'appLog.export.viewProgress' })
  await expect.element(viewProgress).toBeVisible()
  conversationLogExports.byTaskId.get.mockResolvedValueOnce({
    task_id: previousTaskId,
    status: 'processing',
    estimated_rows: 4,
  })
  await viewProgress.click()
  await expect.element(dialog.getByText('appLog.export.progressPreparing')).toBeVisible()
  await dialog.getByRole('button', { name: 'common.operation.close' }).last().click()
  await expect.element(dialog).not.toBeInTheDocument()

  latestTask = createLatestTask({ status: 'ready' })
  const refreshHold = hold(conversationLogExports.latest.get)
  await trigger.click()
  await refreshHold.arrived
  await expect.element(dialog.getByRole('status')).toHaveTextContent('appLog.export.loading')
  await expect.element(viewProgress).not.toBeInTheDocument()

  refreshHold.release()
  await expect
    .element(lastExport.getByRole('link', { name: 'common.operation.download' }))
    .toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeEnabled()
  expect(downloadRequests).toEqual([])
})

it('does not disable the open form or refetch latest on window focus', async () => {
  onTestFinished(() => focusManager.setFocused(undefined))
  const { trigger, dialog } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId
  await trigger.click()
  const period = dialog.getByRole('combobox', { name: 'appLog.export.timeRange' })
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeEnabled()
  await period.click()
  await userEvent.keyboard('{Escape}')
  await expect.element(period).toHaveFocus()

  const callsBefore = conversationLogExports.latest.get.mock.calls.length
  focusManager.setFocused(false)
  focusManager.setFocused(true)
  await expect.element(period).toBeEnabled()
  await expect.element(period).toHaveFocus()
  expect(conversationLogExports.latest.get).toHaveBeenCalledTimes(callsBefore)
})

it('can export the same filters again after a CSV is ready', async () => {
  const { screen, trigger, dialog, lastExport } = await renderLogs()
  const { conversationLogExports } = fake.console.apps.byAppId
  const progress = dialog.filter({ has: page.getByRole('progressbar') })
  const progressDownload = progress.getByRole('link', { name: 'try downloading it again' })
  const progressClose = progress.getByRole('button', { name: 'common.operation.close' }).last()
  await expect.element(screen.getByText(sampleConversation.summary, { exact: true })).toBeVisible()
  await trigger.click()
  const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })
  await submit.click()
  await expect.element(progressDownload).toBeVisible()
  await progressClose.click()

  await trigger.click()
  const download = lastExport.getByRole('link', { name: 'common.operation.download' })
  await expect.element(download).toBeVisible()
  await expect.element(submit).toBeEnabled()
  await submit.click()
  await expect.element(progressDownload).toBeVisible()
  const secondTaskId = conversationLogExports.byTaskId.get.mock.lastCall?.[0].params.task_id
  expect(secondTaskId).toBeDefined()
  expect(secondTaskId).not.toBe(taskId)
  await expect
    .element(progressDownload)
    .toHaveAttribute(
      'href',
      `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${secondTaskId}`,
    )
  await progressClose.click()

  const latestHold = hold(conversationLogExports.latest.get)
  await trigger.click()
  await latestHold.arrived
  await expect.element(submit).toBeDisabled()
  await expect.element(download).not.toBeInTheDocument()

  latestHold.release()
  await expect.element(download).toBeVisible()
  await expect.element(submit).toBeEnabled()
  await expect
    .element(download)
    .toHaveAttribute(
      'href',
      `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${secondTaskId}`,
    )
})

it('keeps the download link available when a follow-up email status poll fails after ready', async () => {
  const { trigger, dialog } = await renderLogs({ isEmailSetup: true })
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  byTaskId.get
    .mockImplementationOnce(({ params }) => ({
      task_id: params.task_id,
      status: 'ready',
      estimated_rows: 4,
      email_notification: 'waiting',
    }))
    .mockImplementation(() => {
      throw apiError({ status: 500, message: 'Internal error' })
    })

  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  const progressDownload = dialog.getByRole('link', { name: 'try downloading it again' })
  await expect.element(progressDownload).toBeVisible()
  const href = `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${taskId}`
  await expect.poll(() => downloadRequests).toEqual([href])
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('appLog.export.statusFailed')
  await expect.element(progressDownload).toBeVisible()

  byTaskId.get.mockResolvedValueOnce({
    task_id: taskId,
    status: 'ready',
    estimated_rows: 4,
    email_notification: 'queued',
  })
  await dialog.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  await expect.element(progressDownload).toBeVisible()
  expect(downloadRequests).toEqual([href])
})
