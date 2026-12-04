import type {
  ConversationLogExportLatestTaskResponse,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import { page, userEvent } from 'vite-plus/test/browser'
import appLogCopy from '@/i18n/locales/en-US/app-log.json'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { hold, setupFakeApi } from '@/test/fake-api'
import { downloadUrl } from '@/utils/download'
import { logsStateCache } from '../list-query'
import { appId, renderConversationLogExport as renderLogs } from './log-export-fixtures'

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
      'export.previewChatflowDescription': copy['export.previewChatflowDescription'],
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

const taskId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e40'
const retryTaskId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e42'
const endUserId = 'e0c627f9-78d3-4dce-86a0-a19e245f465b'
const accountId = 'd6a3e13f-d925-445e-a0a8-6332f5074195'
const olderEndUser = {
  id: '2f2f1e18-7d83-45ef-8840-7d7c5802595f',
  label: 'customer-42',
  source: 'end-user' as const,
}
const sampleConversations: ConversationWithSummary[] = [
  {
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
  },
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
  const { trigger, dialog, lastExport } = await renderLogs()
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
    failOriginalTask: () => {
      originalStatus = 'failed'
    },
  }
}

async function retryWithSameFilters() {
  const { byTaskId, post } = fake.console.apps.byAppId.conversationLogExports
  const firstRequest = post.mock.calls[0]?.[0].body
  expect(firstRequest).toMatchObject({ annotation_status: 'annotated', end_user_ids: [endUserId] })
  await progressDialog.getByRole('button', { name: 'appLog.export.tryAgain' }).click()

  await expect.element(progressReady).toBeVisible()
  expect(byTaskId.get.mock.lastCall?.[0].params.task_id).toBe(retryTaskId)
  expect(post.mock.calls.map(([{ body }]) => body)).toEqual([firstRequest, firstRequest])
}

it('retries a failed export as a new task with the same filters', async () => {
  await submitFilteredExport('failed')
  await expect.element(progressDialog.getByRole('alert')).toHaveTextContent('appLog.export.failed')
  await retryWithSameFilters()
})

it('retries a failed export as a new task after reopening its progress', async () => {
  const { trigger, lastExport, failOriginalTask } = await submitFilteredExport('processing')
  const preparing = progressDialog.getByText('appLog.export.progressPreparing')
  await expect.element(preparing).toBeVisible()
  await progressClose.click()
  await expect.element(progressDialog).not.toBeInTheDocument()
  await trigger.click()
  await lastExport.getByRole('button', { name: 'appLog.export.viewProgress' }).click()
  await expect.element(preparing).toBeVisible()
  failOriginalTask()
  await expect.element(progressDialog.getByRole('alert')).toHaveTextContent('appLog.export.failed')
  await retryWithSameFilters()
})

it('keeps the export dialog height stable while recounting after an identity change', async () => {
  await page.viewport(768, 900)
  const { trigger, dialog } = await renderLogs({ mode: 'advanced-chat' })
  const { conversationLogExports } = fake.console.apps.byAppId
  await trigger.click()
  const count = dialog.getByRole('status')
  await expect.element(count).toHaveTextContent('2 conversations · 4 CSV rows')
  await expect
    .element(dialog.getByText(appLogCopy['export.previewChatflowDescription'], { exact: true }))
    .toBeVisible()
  const dialogHeight = () => (dialog.element() as HTMLElement).offsetHeight
  const initialHeight = dialogHeight()

  const recount = hold(conversationLogExports.preview.get)
  await dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }).click()
  await page.getByRole('option', { name: /^user-1024 · / }).click()
  await recount.arrived
  await expect.element(count).toHaveTextContent('appLog.export.loading')
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeDisabled()
  expect(dialogHeight()).toBe(initialHeight)

  recount.release()
  await expect.element(count).toHaveTextContent('1 conversation · 2 CSV rows')
  expect(dialogHeight()).toBe(initialHeight)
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
