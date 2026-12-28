import type { ConversationLogExportLatestTaskResponse } from '@dify/contracts/api/console/apps/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import {
  captureLogExportDownloads,
  clearLogExportSubmissionStorage,
  logExportResultDismissHandlers,
  mockLogExportDownloadUrlResponse,
} from '@/features/log-export/__tests__/test-helpers'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { logsStateCache } from '../list-query'
import {
  appId,
  endUserId,
  renderConversationLogExport as renderLogs,
  sampleConversation,
  taskId,
} from './log-export-fixtures'

// boundary: Return ready: true from useTranslation while keeping semantic keys for controls.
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

// boundary: Supply the docs URL without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const retryTaskId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e42'

const toIsoUtc = (value?: string | null) =>
  value ? new Date(`${value.replace(' ', 'T')}:00Z`).toISOString() : null

let latestTask: ConversationLogExportLatestTaskResponse | null = null

beforeEach(() => {
  clearLogExportSubmissionStorage(TEST_WORKSPACE_ID, 'conversation', appId)
  captureLogExportDownloads()
})

const fake = setupFakeApi(() => {
  logsStateCache.clear()
  latestTask = null
  let nextTaskId = taskId
  return {
    console: {
      workspaces: { current: { logExports: logExportResultDismissHandlers } },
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
            preview: { get: () => ({ counts: { conversation_count: 1, message_count: 2 } }) },
            post: ({ body }) => {
              latestTask = {
                task_id: nextTaskId,
                status: 'pending',
                estimated_rows: body.estimated_rows ?? null,
                identity_labels: body.identity_labels ?? [],
                filters: {
                  start: toIsoUtc(body.start),
                  end: toIsoUtc(body.end),
                  keyword: body.keyword ?? null,
                  annotation_status: body.annotation_status ?? 'all',
                  sort_by: body.sort_by ?? '-created_at',
                  end_user_ids: body.end_user_ids ?? [],
                  account_ids: body.account_ids ?? [],
                },
              }
              nextTaskId = retryTaskId
              return {
                task_id: latestTask.task_id,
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
              downloadUrl: {
                post: ({ params }) =>
                  mockLogExportDownloadUrlResponse('conversation', params.app_id, params.task_id),
              },
            },
          },
        },
      },
    },
  }
})

const progressDialog = page.getByRole('dialog', { name: 'appLog.export.title' })
const progressClose = progressDialog.getByRole('button', { name: 'common.operation.close' }).last()
const progressReady = progressDialog.getByText('appLog.export.progressReady', { exact: true })
const retryExport = progressDialog.getByRole('button', { name: 'appLog.export.tryAgain' })
const progressAlert = progressDialog.getByRole('alert')

async function submitFilteredExport(initialStatus: 'processing' | 'failed') {
  const { trigger, dialog, lastExport, activeExport } = await renderLogs()
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  let originalStatus = initialStatus
  byTaskId.get.mockImplementation(({ params }) => {
    const status = params.task_id === taskId ? originalStatus : 'ready'
    if (latestTask?.task_id === params.task_id) latestTask = { ...latestTask, status }
    return { task_id: params.task_id, status, estimated_rows: 2 }
  })

  await trigger.click()
  await dialog.getByRole('combobox', { name: 'appLog.filter.annotationStatus' }).click()
  await page.getByRole('option', { name: /^appLog.filter.annotation.annotated:/ }).click()
  await dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }).click()
  await page.getByRole('option', { name: /^user-1024 · / }).click()
  await userEvent.keyboard('{Escape}')
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()

  return {
    trigger,
    lastExport,
    activeExport,
    failOriginalTask: () => {
      originalStatus = 'failed'
    },
  }
}

function expectRepeatedExportFilters(requestCount: number) {
  const { post } = fake.console.apps.byAppId.conversationLogExports
  const requests = post.mock.calls.map(([{ body }]) => body)
  const [firstRequest] = requests
  expect(firstRequest).toMatchObject({ annotation_status: 'annotated', end_user_ids: [endUserId] })
  expect(requests).toEqual(Array.from({ length: requestCount }, () => firstRequest))
}

it('checks latest without creating another export when the retry response is lost', async () => {
  const { lastExport } = await submitFilteredExport('failed')
  const { latest, post } = fake.console.apps.byAppId.conversationLogExports
  await expect.element(progressAlert).toHaveTextContent('appLog.export.failed')
  const lostRetry = hold(post)
  await retryExport.click()
  await lostRetry.arrived
  if (latestTask) latestTask = { ...latestTask, task_id: retryTaskId, status: 'ready' }
  latest.get.mockRejectedValueOnce(networkError())
  lostRetry.reject(networkError())

  const retryStatus = progressDialog.getByRole('button', { name: 'common.operation.retry' })
  await expect.element(progressAlert).toHaveTextContent('requestErrors.generic.network')
  await expect.element(retryExport).not.toBeInTheDocument()
  const statusCheck = hold(latest.get)
  await retryStatus.click()
  await statusCheck.arrived
  await expect.element(retryStatus).toBeDisabled()
  await expect.element(progressClose).toBeEnabled()
  statusCheck.reject(networkError())
  await expect.element(retryStatus).toBeEnabled()
  expect(post).toHaveBeenCalledTimes(2)
  await retryStatus.click()

  const download = lastExport.getByRole('button', { name: 'common.operation.download' })
  await expect.element(download).toBeVisible()
  await download.click()
  await expect
    .poll(
      () =>
        fake.console.apps.byAppId.conversationLogExports.byTaskId.downloadUrl.post.mock
          .lastCall?.[0].params.task_id,
    )
    .toBe(retryTaskId)
  await expect.element(progressAlert).not.toBeInTheDocument()
  expectRepeatedExportFilters(2)
})

it('keeps the reopened failed export retriable when a retry request fails', async () => {
  const { trigger, activeExport, failOriginalTask } = await submitFilteredExport('processing')
  const { byTaskId, post } = fake.console.apps.byAppId.conversationLogExports
  const preparing = progressDialog.getByText('appLog.export.progressPreparing')
  await expect.element(preparing).toBeVisible()
  await progressClose.click()
  await expect.element(progressDialog).not.toBeInTheDocument()
  await trigger.click()
  await activeExport.getByRole('button', { name: 'appLog.export.viewProgress' }).click()
  await expect.element(preparing).toBeVisible()
  failOriginalTask()
  await expect.element(progressAlert).toHaveTextContent('appLog.export.failed')

  const failedRetry = hold(post)
  await retryExport.click()
  await failedRetry.arrived
  await expect.element(progressClose).toBeDisabled()
  failedRetry.reject(apiError({ status: 503, message: 'Unavailable' }))
  await expect.element(retryExport).toBeEnabled()
  await expect.element(progressAlert).toHaveTextContent('appLog.export.failed')
  await retryExport.click()
  await expect.element(progressReady).toBeVisible()
  expect(byTaskId.get.mock.lastCall?.[0].params.task_id).toBe(retryTaskId)
  expectRepeatedExportFilters(3)
})

it('allows retrying immediately when latest returns null after a failed retry request', async () => {
  await submitFilteredExport('failed')
  const { byTaskId, latest, post } = fake.console.apps.byAppId.conversationLogExports
  await expect.element(progressAlert).toHaveTextContent('appLog.export.failed')

  post.mockRejectedValueOnce(apiError({ status: 503, message: 'Unavailable' }))
  latest.get.mockResolvedValueOnce({ task: null })
  await retryExport.click()

  await expect.element(retryExport).toBeEnabled()
  await expect.element(progressAlert).toHaveTextContent('appLog.export.failed')
  await retryExport.click()

  await expect.element(progressReady).toBeVisible()
  expect(byTaskId.get.mock.lastCall?.[0].params.task_id).toBe(retryTaskId)
  expectRepeatedExportFilters(3)
})
