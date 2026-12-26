import type {
  ConversationLogExportLatestTaskResponse,
  ConversationWithSummary,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ComponentProps } from 'react'
import type { CapturedLogExportDownload } from '@/features/log-export/__tests__/test-helpers'
import { page, userEvent } from 'vite-plus/test/browser'
import {
  captureLogExportDownloads,
  clearLogExportSubmissionStorage,
  expectedLogExportDownload,
  logExportResultDismissHandlers,
  mockLogExportDownloadHref,
  mockLogExportDownloadUrlResponse,
} from '@/features/log-export/__tests__/test-helpers'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { hold, setupFakeApi } from '@/test/fake-api'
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
  const { createInstance } = await import('i18next')
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const { default: copy } = await import('@/i18n/locales/en-US/app-log.json')
  const i18n = createInstance()
  await i18n.init({ lng: 'en-US', keySeparator: false, resources: { 'en-US': { appLog: copy } } })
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
      'filter.annotationStatus': copy['filter.annotationStatus'],
    })
  const singular = createMock('one')
  const plural = createMock('other')
  return {
    ...original,
    ...plural,
    Trans: (props: ComponentProps<typeof original.Trans>) => (
      <original.Trans {...props} i18n={i18n} />
    ),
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
let downloadRequests: CapturedLogExportDownload[]

beforeEach(() => {
  clearLogExportSubmissionStorage(TEST_WORKSPACE_ID, 'conversation', appId)
  downloadRequests = captureLogExportDownloads()
})

const fake = setupFakeApi(() => {
  logsStateCache.clear()
  latestTask = null
  return {
    console: {
      workspaces: { current: { logExports: logExportResultDismissHandlers } },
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
          logDeletions: {
            latest: { get: () => ({ task: null }) },
            preview: {
              post: () => ({
                target_name: 'Support Assistant',
                preview_id: '5394f0be-51b1-461b-9f15-dfa366df4859',
                log_count: 2,
                row_count: 11,
              }),
            },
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
                task_id: taskId,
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
    .element(dialog.getByRole('combobox', { name: 'appLog.filter.timeRange' }))
    .toHaveTextContent('appLog.filter.period.last7days')
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
    .toHaveTextContent('appLog.filter.identitiesAll')
  await expect.element(dialog.getByText(`appLog.export.${descKey}`, { exact: true })).toBeVisible()
})

it('selects and deselects multiple identities in the toolbar filter and returns focus on Escape', async () => {
  const { screen } = await renderLogs({ mode: 'advanced-chat' })
  const { chatConversations } = fake.console.apps.byAppId
  const label = 'appLog.table.header.endUser'
  const listIdentity = screen.getByRole('combobox', { name: label, exact: false })

  await expect.element(listIdentity).toHaveTextContent(label)
  await listIdentity.click()
  const picker = page.getByRole('dialog', { name: label })
  const endUserOption = picker.getByRole('option', {
    name: /user-1024 · appLog\.filter\.identityEndUser/,
  })
  const accountOption = picker.getByRole('option', {
    name: /Mia Chen · appLog\.filter\.identityAccount/,
  })
  await endUserOption.click()
  await accountOption.click()
  await expect
    .poll(() => chatConversations.get.mock.lastCall?.[0].query)
    .toMatchObject({ account_ids: [accountId], end_user_ids: [endUserId] })
  await expect
    .element(listIdentity)
    .toHaveTextContent(`common.dynamicSelect.selected:${JSON.stringify({ count: 2 })}`)

  await accountOption.click()
  await expect.element(listIdentity).toHaveTextContent('user-1024')
  await expect.element(listIdentity).toHaveAccessibleName(`${label} user-1024`)

  await endUserOption.click()
  await userEvent.keyboard('{Escape}')
  await expect.element(listIdentity).toHaveFocus()
  await expect.element(listIdentity).toHaveTextContent(label)
  await expect.element(screen.getByRole('cell', { name: 'Mia Chen' })).toBeVisible()
  await expect.element(screen.getByRole('cell', { name: 'user-1024' })).toBeVisible()
})

it('reveals a long selected identity when reopening the picker by keyboard', async () => {
  const sessionId = `session-${'0123456789abcdef'.repeat(6)}`
  fake.console.apps.byAppId.chatConversations.get.mockResolvedValue({
    data: [{ ...sampleConversation, from_end_user_session_id: sessionId }],
    total: 1,
    page: 1,
    limit: 10,
    has_more: false,
  })
  const { screen } = await renderLogs()
  const label = 'appLog.table.header.endUser'
  const trigger = screen.getByRole('combobox', { name: label, exact: false })
  await trigger.click()
  const picker = page.getByRole('dialog', { name: label })
  await picker.getByRole('option', { name: sessionId, exact: false }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(trigger).toHaveFocus()
  await expect.element(trigger).toHaveAccessibleName(`${label} ${sessionId}`)
  await userEvent.keyboard('{Enter}')
  const selectedOption = picker.getByRole('option', { name: sessionId, exact: false })
  await expect.element(selectedOption).toBeVisible()
  await expect.element(selectedOption).toHaveAttribute('aria-selected', 'true')
})

it('previews the message count and submits a Completion export with the list identities', async () => {
  const { screen, trigger, dialog } = await renderLogs({ mode: 'completion' })
  const { completionConversations, conversationLogExports } = fake.console.apps.byAppId
  await screen.getByRole('combobox', { name: 'appLog.table.header.endUser' }).click()
  await page.getByRole('option', { name: /^user-1024 · / }).click()
  await page.getByRole('option', { name: /^Mia Chen · / }).click()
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
    .poll(() => downloadRequests)
    .toEqual([expectedLogExportDownload(mockLogExportDownloadHref('conversation', appId, taskId))])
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

  const search = picker.getByRole('searchbox', { name: 'common.operation.search' })
  await search.fill('42')
  await picker.getByRole('option', { name: /^customer-42 · / }).click()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('2 conversations · 4 CSV rows')
  await search.fill('no-such-identity')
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
    .element(reopened.lastExport.getByRole('button', { name: 'common.operation.download' }))
    .toBeVisible()
})

// spec: app-log-deletion/preserve-export-access-for-non-owners
it('keeps the export-only dialog for workspace admins', async () => {
  const { screen, trigger, dialog } = await renderLogs()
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
    const { trigger, dialog } = await renderLogs({ role: 'owner', mode })
    await trigger.click()
    await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
    await expect.element(dialog.getByRole('combobox', { name: 'Annotation status' })).toBeEnabled()
    await expect
      .element(dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
      .toBeEnabled()
  },
)

// spec: app-log-deletion/resolve-unsupported-filters-before-preview
it('leaves the keyword on the conversation list when opening Delete', async () => {
  const { screen, trigger, dialog } = await renderLogs({ role: 'owner' })
  const search = screen.getByRole('searchbox', { name: 'common.operation.search' })
  await search.fill('refund')
  await expect
    .poll(() => fake.console.apps.byAppId.chatConversations.get.mock.lastCall?.[0].query?.keyword)
    .toBe('refund')
  await trigger.click()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  await expect.element(dialog.getByRole('note')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('combobox', { name: 'Annotation status' })).toBeEnabled()
  await userEvent.keyboard('{Escape}')
  await expect.element(search).toHaveValue('refund')
})

// spec: app-log-deletion/select-a-bounded-deletion-period
// spec: app-log-deletion/review-the-applicable-filters
it('requires a bounded deletion period and isolates the Chatflow filters until close', async () => {
  const { screen, trigger, dialog } = await renderLogs({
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
  const annotation = dialog.getByRole('combobox', { name: 'Annotation status' })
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

it('copies Chatflow list filters including all time into export while keeping edits isolated', async () => {
  const { screen, trigger, dialog } = await renderLogs({ mode: 'advanced-chat' })
  const { chatConversations, conversationLogExports } = fake.console.apps.byAppId
  const identityLabel = 'appLog.table.header.endUser'
  const listIdentity = screen.getByRole('combobox', { name: identityLabel })

  await listIdentity.click()
  await page.getByRole('option', { name: /^user-1024 · / }).click()
  await userEvent.keyboard('{Escape}')
  await expect
    .poll(() => chatConversations.get.mock.lastCall?.[0].query)
    .toMatchObject({ end_user_ids: [endUserId] })

  await screen.getByRole('combobox', { name: 'appLog.filter.period.last7days' }).click()
  await page.getByRole('option', { name: 'appLog.filter.period.allTime' }).click()
  await expect.poll(() => chatConversations.get.mock.lastCall?.[0].query?.start).toBeUndefined()

  await trigger.click()
  const exportIdentity = dialog.getByRole('combobox', { name: identityLabel })
  const exportPeriod = dialog.getByRole('combobox', { name: 'appLog.filter.timeRange' })
  await expect.element(exportIdentity).toHaveTextContent('user-1024')
  await expect.element(exportPeriod).toHaveTextContent('appLog.filter.period.allTime')
  await expect
    .poll(() => conversationLogExports.preview.get.mock.lastCall?.[0].query)
    .toMatchObject({
      end_user_ids: [endUserId],
    })
  expect(conversationLogExports.preview.get.mock.lastCall?.[0].query).not.toHaveProperty('start')
  expect(conversationLogExports.preview.get.mock.lastCall?.[0].query).not.toHaveProperty('end')

  await exportPeriod.click()
  await page.getByRole('option', { name: 'appLog.filter.period.last7days' }).click()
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
  await expect.element(exportPeriod).toHaveTextContent('appLog.filter.period.allTime')
  await expect.element(exportIdentity).toHaveTextContent('user-1024')
})

it('keeps keyboard focus on the download-again button while pending and ignores duplicate activation', async () => {
  const { trigger, dialog } = await renderLogs({ mode: 'completion' })
  const { byTaskId } = fake.console.apps.byAppId.conversationLogExports
  await trigger.click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()
  await expect.element(progressReady).toBeVisible()
  await expect.poll(() => downloadRequests.length).toBe(1)

  const pendingManual = hold(byTaskId.downloadUrl.post)
  const downloadAgain = progressDialog.getByRole('button', { name: 'try downloading it again' })
  await downloadAgain.click()
  await pendingManual.arrived
  await expect.element(downloadAgain).toHaveAttribute('aria-disabled', 'true')
  await expect.element(downloadAgain).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  expect(byTaskId.downloadUrl.post).toHaveBeenCalledTimes(2)

  pendingManual.release()
  await expect.poll(() => downloadRequests.length).toBe(2)
  await expect.element(downloadAgain).not.toHaveAttribute('aria-disabled')
  expect(downloadRequests[1]).toEqual(expectedLogExportDownload('conversation', appId, taskId))
})
