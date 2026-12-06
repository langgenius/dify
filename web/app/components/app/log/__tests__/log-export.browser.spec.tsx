import type {
  ConversationLogExportLatestTaskResponse,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { downloadUrl } from '@/utils/download'
import { logsStateCache } from '../list-query'
import {
  appId,
  endUserId,
  renderConversationLogExport as renderLogs,
  sampleConversation,
  taskId,
} from './log-export-fixtures'

// boundary: Use English copy for interpolated counts and descriptions while keeping semantic keys for controls.
vi.mock('react-i18next', async (importOriginal) => {
  const original = await importOriginal<typeof import('react-i18next')>()
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: copy } = await import('@/i18n/locales/en-US/app-log.json')
  const interpolateCount = (message: string) => message.replace('{{count, number}}', '{{count}}')
  const createMock = (category: 'one' | 'other') =>
    createReactI18nextMock({
      'export.previewRowCount': interpolateCount(copy[`export.previewRowCount_${category}`]),
      'export.previewConversationCount': interpolateCount(
        copy[`export.previewConversationCount_${category}`],
      ),
      'export.previewMessageCount': interpolateCount(
        copy[`export.previewMessageCount_${category}`],
      ),
      'export.subtitle': copy['export.subtitle'],
      'export.annotationStatus': copy['export.annotationStatus'],
    })
  const singular = createMock('one')
  const plural = createMock('other')
  return {
    ...original,
    ...plural,
    useTranslation: (...args: Parameters<typeof plural.useTranslation>) => {
      const translation = plural.useTranslation(...args)
      const { t: singularT } = singular.useTranslation(...args)
      return {
        ...translation,
        t: (key: unknown, options?: Record<string, unknown>) =>
          (options?.count === 1 ? singularT : translation.t)(key, options),
        ready: true,
      }
    },
  }
})

// boundary: Supply the docs URL without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

// boundary: Observe download requests without navigating away from the test.
vi.mock('@/utils/download', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/download')>()),
  downloadUrl: vi.fn(),
}))

const retryTaskId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e42'
const accountId = 'd6a3e13f-d925-445e-a0a8-6332f5074195'
const olderEndUser = {
  id: '2f2f1e18-7d83-45ef-8840-7d7c5802595f',
  label: 'customer-42',
  source: 'end-user' as const,
}
const sampleConversations: ConversationWithSummary[] = [
  sampleConversation,
  {
    id: 'conversation-2',
    name: 'Change the email on my account',
    summary: 'Change the email on my account',
    from_end_user_id: null,
    from_account_id: accountId,
    from_account_name: 'Mia Chen',
    from_source: 'console',
    annotated: false,
    status: 'normal',
    message_count: 2,
    created_at: 1794951300,
    updated_at: 1794951420,
  },
]

const completionItems = [
  {
    id: 'completion-1',
    name: 'Draft a refund reply',
    from_end_user_id: endUserId,
    from_end_user_session_id: 'user-1024',
    from_source: 'api',
    annotated: false,
    status: 'normal',
    created_at: 1794951000,
    updated_at: 1794951120,
    message: {
      id: 'message-1',
      inputs: {},
      query: 'Draft a refund reply',
      answer: 'Sure, here is a draft.',
      message: 'Draft a refund reply',
      message_tokens: 10,
      answer_tokens: 12,
      provider_response_latency: 0.4,
      from_source: 'api',
      from_end_user_id: endUserId,
      created_at: 1794951000,
    },
  },
  {
    id: 'completion-2',
    name: 'Summarize ticket',
    from_end_user_id: null,
    from_account_id: accountId,
    from_account_name: 'Mia Chen',
    from_source: 'console',
    annotated: false,
    status: 'normal',
    created_at: 1794951300,
    updated_at: 1794951420,
    message: {
      id: 'message-2',
      inputs: {},
      query: 'Summarize ticket',
      answer: 'Ticket summary.',
      message: 'Summarize ticket',
      message_tokens: 8,
      answer_tokens: 6,
      provider_response_latency: 0.3,
      from_source: 'console',
      from_account_id: accountId,
      created_at: 1794951300,
    },
  },
]

const toIsoUtc = (value?: string | null) =>
  value ? new Date(`${value.replace(' ', 'T')}:00Z`).toISOString() : null

let latestTask: ConversationLogExportLatestTaskResponse | null = null

const fake = setupFakeApi(() => {
  logsStateCache.clear()
  latestTask = null
  let nextTaskId = taskId
  return {
    console: {
      apps: {
        byAppId: {
          annotations: { count: { get: () => ({ count: 2 }) } },
          chatConversations: {
            get: ({ query }) => {
              const matched = sampleConversations.filter((item) => {
                const endUsers = query?.end_user_ids ?? []
                const accounts = query?.account_ids ?? []
                if (!endUsers.length && !accounts.length) return true
                return (
                  (item.from_end_user_id != null && endUsers.includes(item.from_end_user_id)) ||
                  (item.from_account_id != null && accounts.includes(item.from_account_id))
                )
              })
              return { data: matched, total: matched.length, page: 1, limit: 10, has_more: false }
            },
            identityOptions: {
              get: ({ query }) => ({
                data: query.keyword.includes('42') ? [olderEndUser] : [],
              }),
            },
          },
          completionConversations: {
            get: () => ({
              data: completionItems,
              total: completionItems.length,
              page: 1,
              limit: 10,
              has_more: false,
            }),
          },
          conversationLogExports: {
            latest: { get: () => ({ task: latestTask }) },
            preview: {
              get: ({ query }) => {
                const selectedCount =
                  (query?.end_user_ids?.length ?? 0) + (query?.account_ids?.length ?? 0)
                const conversations = selectedCount || 2
                return {
                  counts: { conversation_count: conversations, message_count: conversations * 2 },
                }
              },
            },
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

it.each([
  ['chat', 'previewConversationDescription'],
  ['agent-chat', 'previewConversationDescription'],
  ['completion', 'previewCompletionDescription'],
] as const)('uses the list filters and explains the CSV contents for %s', async (mode, descKey) => {
  const { screen, trigger, dialog } = await renderLogs({ mode })
  await expect
    .element(screen.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
    .toBeVisible()
  await trigger.click()
  await expect
    .element(dialog)
    .toHaveAccessibleDescription('Export logs of Support Assistant as a CSV file.')
  await expect.element(dialog.getByRole('combobox', { name: 'Annotation status' })).toBeVisible()
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.export.timeRange' }))
    .toHaveTextContent('appLog.filter.period.last7days')
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
    .toHaveTextContent('appLog.export.identitiesAll')
  await expect.element(dialog.getByText(`appLog.export.${descKey}`, { exact: true })).toBeVisible()
})

it('defaults the list to all identities and clears specific selections from the field', async () => {
  const { screen } = await renderLogs({ mode: 'advanced-chat' })
  const { chatConversations } = fake.console.apps.byAppId
  const label = 'appLog.table.header.endUser'
  const listIdentity = screen.getByRole('combobox', { name: label })
  const clear = screen.getByRole('button', {
    name: `appLog.export.clearFilter:${JSON.stringify({ label })}`,
  })

  await expect.element(listIdentity.getByText('appLog.status.all', { exact: true })).toBeVisible()
  await listIdentity.click()
  await expect
    .element(page.getByRole('option', { name: 'appLog.status.all' }))
    .not.toBeInTheDocument()
  await page.getByRole('option', { name: 'user-1024' }).click()
  await page.getByRole('option', { name: 'Mia Chen' }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .poll(() => chatConversations.get.mock.lastCall?.[0].query)
    .toMatchObject({ account_ids: [accountId], end_user_ids: [endUserId] })
  await expect
    .element(listIdentity)
    .toHaveTextContent(`common.dynamicSelect.selected:${JSON.stringify({ count: 2 })}`)

  await clear.click()
  await expect.element(listIdentity.getByText('appLog.status.all', { exact: true })).toBeVisible()
  await expect.element(clear).not.toBeInTheDocument()
})

it('previews the message count and submits a Completion export with the list identities', async () => {
  const { screen, trigger, dialog } = await renderLogs({ mode: 'completion' })
  const { completionConversations, conversationLogExports } = fake.console.apps.byAppId
  await screen.getByRole('combobox', { name: 'appLog.table.header.endUser' }).click()
  await page.getByRole('option', { name: 'user-1024' }).click()
  await page.getByRole('option', { name: 'Mia Chen' }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .poll(() => completionConversations.get.mock.lastCall?.[0].query)
    .toMatchObject({ end_user_ids: [endUserId], account_ids: [accountId] })
  expect(completionConversations.get.mock.lastCall?.[0].query).not.toHaveProperty('sort_by')

  await trigger.click()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('4 messages')
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressReady).toBeVisible()
  await expect
    .poll(() => vi.mocked(downloadUrl).mock.lastCall?.[0])
    .toEqual({
      url: `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${taskId}?auto_download=1`,
      target: expect.any(String),
      rel: '',
    })
  expect(conversationLogExports.post.mock.calls.map(([{ body }]) => body)).toEqual([
    expect.objectContaining({
      estimated_rows: 4,
      end_user_ids: [endUserId],
      account_ids: [accountId],
    }),
  ])
})

it('can select identities beyond the visible Logs page and restores the last export after remount', async () => {
  const { screen, trigger, dialog } = await renderLogs({ mode: 'agent-chat' })
  const { conversationLogExports } = fake.console.apps.byAppId
  await trigger.click()

  const identityLabel = 'appLog.table.header.endUser'
  const exportIdentity = dialog.getByRole('combobox', { name: identityLabel })
  await exportIdentity.click()
  const picker = page.getByRole('dialog', { name: identityLabel })
  await picker.getByRole('option', { name: /^user-1024 · / }).click()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('1 conversation · 2 CSV rows')

  const search = picker.getByRole('combobox', { name: 'common.operation.search' })
  await search.fill('42')
  await picker.getByRole('option', { name: /^customer-42 · / }).click()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('2 conversations · 4 CSV rows')
  await search.click()
  await userEvent.keyboard('{Enter}')
  await expect.element(picker).toBeVisible()
  expect(conversationLogExports.post).not.toHaveBeenCalled()
  await userEvent.keyboard('{Escape}')
  await expect.element(picker).not.toBeInTheDocument()
  await expect.element(dialog).toBeVisible()

  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressReady).toBeVisible()
  await progressClose.click()
  await screen.unmount()

  const reopened = await renderLogs({ mode: 'agent-chat' })
  await reopened.trigger.click()
  await expect.element(reopened.lastExport.getByText(/user-1024/)).toBeVisible()
  await expect.element(reopened.lastExport.getByText(/customer-42/)).toBeVisible()
  await expect
    .element(reopened.lastExport.getByRole('link', { name: 'common.operation.download' }))
    .toBeVisible()
})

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
  await dialog.getByRole('combobox', { name: 'Annotation status' }).click()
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
  await expect.element(progressAlert).toHaveTextContent('appLog.export.statusFailed')
  await expect.element(retryExport).not.toBeInTheDocument()
  const statusCheck = hold(latest.get)
  await retryStatus.click()
  await statusCheck.arrived
  await expect.element(retryStatus).toBeDisabled()
  statusCheck.reject(networkError())
  await expect.element(retryStatus).toBeEnabled()
  expect(post).toHaveBeenCalledTimes(2)
  await retryStatus.click()

  const download = lastExport.getByRole('link', { name: 'common.operation.download' })
  await expect
    .element(download)
    .toHaveAttribute(
      'href',
      `/log-exports/${TEST_WORKSPACE_ID}/conversation/${appId}/${retryTaskId}`,
    )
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

it('starts Chatflow exports at seven days and copies the list identity filters', async () => {
  const { screen, trigger, dialog } = await renderLogs({ mode: 'advanced-chat' })
  const { chatConversations, conversationLogExports } = fake.console.apps.byAppId
  const identityLabel = 'appLog.table.header.endUser'
  const listIdentity = screen.getByRole('combobox', { name: identityLabel })

  await listIdentity.click()
  await page.getByRole('option', { name: 'user-1024' }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .poll(() => chatConversations.get.mock.lastCall?.[0].query)
    .toMatchObject({ end_user_ids: [endUserId] })

  await screen.getByRole('combobox', { name: 'appLog.filter.period.last7days' }).click()
  await page.getByRole('option', { name: 'appLog.filter.period.allTime' }).click()
  await expect.poll(() => chatConversations.get.mock.lastCall?.[0].query?.start).toBeUndefined()

  await trigger.click()
  const exportIdentity = dialog.getByRole('combobox', { name: identityLabel })
  const exportPeriod = dialog.getByRole('combobox', { name: 'appLog.export.timeRange' })
  await expect.element(exportIdentity).toHaveTextContent('user-1024')
  await expect.element(exportPeriod).toHaveTextContent('appLog.filter.period.last7days')
  await expect
    .poll(() => conversationLogExports.preview.get.mock.lastCall?.[0].query)
    .toMatchObject({
      end_user_ids: [endUserId],
      start: expect.any(String),
      end: expect.any(String),
    })

  await exportPeriod.click()
  await page.getByRole('option', { name: 'appLog.filter.period.today' }).click()
  await expect.element(exportPeriod).toHaveTextContent('appLog.filter.period.today')
  expect(chatConversations.get.mock.lastCall?.[0].query?.start).toBeUndefined()

  await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await trigger.click()
  await expect.element(exportPeriod).toHaveTextContent('appLog.filter.period.last7days')
  await expect.element(exportIdentity).toHaveTextContent('user-1024')
})
