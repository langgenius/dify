import type {
  ConversationLogExportLatestTaskResponse,
  ConversationLogExportStatusResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { LogExportResultResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { focusManager } from '@tanstack/react-query'
import { createInstance } from 'i18next'
import { useState } from 'react'
import { I18nextProvider } from 'react-i18next'
import { v4 } from 'uuid'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import ConsoleNotificationStack from '@/app/(console)/notification-stack'
import Logs from '@/app/components/app/log'
import {
  appId,
  sampleConversation,
  taskId,
} from '@/app/components/app/log/__tests__/log-export-fixtures'
import { logsStateCache } from '@/app/components/app/log/list-query'
import { MAIN_CONTENT_ID, SkipLink } from '@/app/components/main-nav/skip-link'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import requestErrors from '@/i18n/locales/en-US/request-errors.json'
import time from '@/i18n/locales/en-US/time.json'
import { LOG_EXPORT_RESULTS_CHANGED } from '@/service/console/policies/shared'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { seedCurrentWorkspaceQuery } from '@/test/console/current-workspace'
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryClient, createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { captureLogExportDownloads, logExportAccountId } from './test-helpers'

vi.unmock('react-i18next')

// boundary: Supply the docs URL without mounting the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const secondWorkspace = '8e7c32af-c590-402b-bf25-75d469852e7a'
const secondAccount = '29be925d-843a-4c7a-af50-b702b2ebc788'
const retryId = '4a89d5a0-6223-4ef6-b388-09f8d38d0e41'
const createResult = (
  overrides: Partial<LogExportResultResponse> = {},
): LogExportResultResponse => ({
  kind: 'conversation',
  app_id: appId,
  app_name: 'Support Assistant',
  task_id: taskId,
  status: 'ready',
  start: '2026-12-01T00:00:00Z',
  end: '2026-12-07T23:59:59Z',
  expires_at: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
  ...overrides,
})

type Scope = { workspace_id: string; account_id: string }
const currentScope = { workspace_id: TEST_WORKSPACE_ID, account_id: logExportAccountId }
const scopeKey = (scope: Scope) => `${scope.workspace_id}:${scope.account_id}`
let resultsByScope: Map<string, LogExportResultResponse[]>
const resultPage = (scope: Scope) => resultsByScope.get(scopeKey(scope)) ?? []
let latest: ConversationLogExportLatestTaskResponse | null
let status: ConversationLogExportStatusResponse['status']
let hasActive: boolean

const fake = setupFakeApi(() => {
  logsStateCache.clear()
  resultsByScope = new Map()
  latest = null
  status = 'pending'
  hasActive = false
  return {
    console: {
      notification: {
        get: () => ({ should_show: false, notifications: [] }),
        dismiss: { post: () => ({ result: 'success' }) },
      },
      workspaces: {
        current: {
          logExports: {
            results: {
              get: ({ query }) => ({
                results: resultPage(query),
                next_offset: null,
                has_active: scopeKey(query) === scopeKey(currentScope) && hasActive,
              }),
              byExportKind: {
                byTargetId: {
                  byTaskId: {
                    delete: ({ params, query }) => {
                      resultsByScope.set(
                        scopeKey(query),
                        resultPage(query).filter((result) => result.task_id !== params.task_id),
                      )
                    },
                    post: ({ params, query }) => {
                      resultsByScope.set(
                        scopeKey(query),
                        resultPage(query).filter((result) => result.task_id !== params.task_id),
                      )
                      status = 'pending'
                      hasActive = true
                      return { task_id: retryId, status }
                    },
                  },
                },
              },
            },
          },
        },
      },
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
            latest: { get: () => ({ task: latest }) },
            preview: { get: () => ({ counts: { conversation_count: 1, message_count: 2 } }) },
            post: ({ body }) => {
              status = 'pending'
              hasActive = true
              latest = {
                task_id: taskId,
                status,
                estimated_rows: body.estimated_rows,
                filters: {
                  keyword: null,
                  start: null,
                  end: null,
                  annotation_status: body.annotation_status ?? 'all',
                  sort_by: body.sort_by ?? '-created_at',
                  end_user_ids: body.end_user_ids ?? [],
                  account_ids: body.account_ids ?? [],
                },
              }
              return { task_id: taskId, status, estimated_rows: body.estimated_rows }
            },
            byTaskId: {
              get: ({ params }) => ({ task_id: params.task_id, status, estimated_rows: 2 }),
              cancel: {
                post: ({ params }) => {
                  status = 'canceled'
                  hasActive = false
                  return { task_id: params.task_id, status }
                },
              },
            },
          },
        },
      },
    },
  }
})

const resultApi = () => fake.console.workspaces.current.logExports.results
const resultActions = () => resultApi().byExportKind.byTargetId.byTaskId
const cardRegion = () => page.getByRole('region', { name: 'Export logs', exact: true })
const readyCard = () => page.getByRole('article', { name: 'Log export ready' })
const failedCard = () => page.getByRole('article', { name: 'Log export failed' })
const dialog = () => page.getByRole('dialog', { name: 'Export logs' })
const announcement = () => page.getByRole('status')

function finish(taskStatus: 'ready' | 'failed', id = taskId) {
  status = taskStatus
  hasActive = false
  if (latest) latest = { ...latest, status }
  resultsByScope.set(scopeKey(currentScope), [createResult({ task_id: id, status })])
}

function ConsolePage({ withLogs }: { withLogs: boolean }) {
  const [logs, setLogs] = useState(withLogs)
  return (
    <div className="flex h-dvh flex-col bg-background-body">
      <SkipLink>{common['navigation.skipToMain']}</SkipLink>
      {logs ? (
        <>
          <button type="button" onClick={() => setLogs(false)}>
            Workspace
          </button>
          <Logs
            appDetail={createAppDetailFixture({
              id: appId,
              mode: 'chat',
              name: 'Support Assistant',
            })}
          />
        </>
      ) : (
        <main id={MAIN_CONTENT_ID} className="p-8">
          <h1 className="title-2xl-semi-bold text-text-primary">Workspace</h1>
          <button type="button">Workspace control</button>
        </main>
      )}
      <ConsoleNotificationStack />
    </div>
  )
}

async function renderConsole(withLogs = false, edition: 'CLOUD' | 'COMMUNITY' = 'COMMUNITY') {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { appLog, common, requestErrors, time } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
    queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    accountProfile: { id: logExportAccountId, timezone: 'UTC' },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role: 'admin' },
    systemFeatures: { deployment_edition: edition, is_email_setup: false },
    ...(edition === 'CLOUD' && {
      features: { billing: { subscription: { plan: 'professional' } } },
    }),
  })
  const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
  const { NavigationProvider } = createTestNavigation({ url: '/apps' })
  const screen = await render(
    <NavigationProvider>
      <ConsoleProvider>
        <UrlState>
          <I18nextProvider i18n={i18n}>
            <ConsolePage withLogs={withLogs} />
          </I18nextProvider>
        </UrlState>
      </ConsoleProvider>
    </NavigationProvider>,
  )
  return { screen, queryClient }
}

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

function announceOtherTab() {
  const channel = new BroadcastChannel(LOG_EXPORT_RESULTS_CHANGED)
  channel.postMessage(null)
  channel.close()
}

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

  finish('ready')
  focusManager.setFocused(false)
  focusManager.setFocused(true)
  await expect.element(readyCard()).toBeVisible()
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
  finish('ready')
  await vi.advanceTimersByTimeAsync(1500)
  await vi.advanceTimersByTimeAsync(0)
  await expect.element(readyCard()).toBeVisible()
  const reads = resultApi().get.mock.calls.length
  await vi.advanceTimersByTimeAsync(6000)
  expect(resultApi().get).toHaveBeenCalledTimes(reads)
})

it('consumes a result shown in the open progress dialog rather than replaying it afterwards', async () => {
  captureLogExportDownloads()
  await renderConsole(true)
  await submitFromLogs()
  finish('ready')
  await expect.element(dialog().getByText('CSV ready to download.')).toBeVisible()
  await expect.poll(() => resultActions().delete.mock.calls.length).toBe(1)
  await dialog().getByRole('button', { name: 'Close' }).last().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(readyCard()).not.toBeInTheDocument()
  await expect.element(announcement()).toHaveTextContent('')
  expect(resultPage(currentScope)).toEqual([])
})

it('reconciles a canceled queued export without ever showing a terminal card', async () => {
  await renderConsole(true)
  await submitFromLogs()
  await expect.poll(() => resultApi().get.mock.calls.length).toBeGreaterThanOrEqual(2)
  await dialog().getByRole('button', { name: 'Cancel export' }).click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.poll(() => resultApi().get.mock.calls.length).toBeGreaterThanOrEqual(3)
  const reads = resultApi().get.mock.calls.length
  fakePollingClock()
  await vi.advanceTimersByTimeAsync(6000)
  expect(resultApi().get).toHaveBeenCalledTimes(reads)
  await expect.element(cardRegion()).not.toBeInTheDocument()
})

it('does not auto-dismiss a result, but removes it on the actual export expiry', async () => {
  resultsByScope.set(scopeKey(currentScope), [
    createResult({ expires_at: new Date(Date.now() + 12_000).toISOString() }),
  ])
  const firstRead = hold(resultApi().get)
  await renderConsole()
  await firstRead.arrived
  fakePollingClock()
  firstRead.release()
  await vi.advanceTimersByTimeAsync(0)
  await vi.advanceTimersByTimeAsync(0)
  await expect.element(readyCard()).toBeVisible()
  await vi.advanceTimersByTimeAsync(6000)
  await expect.element(readyCard()).toBeVisible()
  expect(resultApi().get).toHaveBeenCalledTimes(1)
  await vi.advanceTimersByTimeAsync(7000)
  await expect.element(readyCard()).not.toBeInTheDocument()
  expect(resultActions().delete).not.toHaveBeenCalled()
})

it('shows at most three offline results, refills on dismissal, and uses one card on narrow screens', async () => {
  await page.viewport(1280, 800)
  resultsByScope.set(scopeKey(currentScope), [
    createResult({ app_name: 'Newest export' }),
    createResult({ task_id: retryId, app_name: 'Failed report', status: 'failed' }),
    createResult({ task_id: v4(), app_name: 'Workflow summary', kind: 'workflow' }),
    createResult({ task_id: v4(), app_name: 'Agent logs', kind: 'agent' }),
    createResult({
      task_id: v4(),
      app_name: 'Expired export',
      expires_at: '2020-01-01T00:00:00Z',
    }),
  ])
  const { screen } = await renderConsole()
  await expect.element(cardRegion().getByText('View 1 more')).toBeVisible()
  await expect.element(announcement()).toHaveTextContent('')
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect.element(cardRegion().getByText('Agent logs')).not.toBeInTheDocument()
  await cardRegion().getByRole('button', { name: 'View 1 more' }).click()
  await expect.element(cardRegion().getByText('Agent logs')).toBeVisible()
  await expect.element(cardRegion().getByRole('button', { name: 'Download' })).toHaveFocus()
  await cardRegion().getByRole('button', { name: 'Back' }).click()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect
    .element(cardRegion().getByRole('article').first().getByRole('button', { name: 'Download' }))
    .toHaveFocus()
  await cardRegion().getByRole('article').first().getByRole('button', { name: 'Close' }).click()
  await expect.element(cardRegion().getByText('Agent logs')).toBeVisible()
  await expect.poll(() => resultActions().delete.mock.calls.length).toBe(1)

  await page.viewport(390, 720)
  await expect.element(cardRegion().getByText('View 2 more')).toBeVisible()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(1)
  const bounds = cardRegion().element().getBoundingClientRect()
  expect(bounds.left).toBeGreaterThanOrEqual(0)
  expect(bounds.right).toBeLessThanOrEqual(390)
  await screen.unmount()
  await renderConsole()
  await expect.element(failedCard()).toBeVisible()
  await expect.element(cardRegion().getByText('Newest export')).not.toBeInTheDocument()
  await expect.element(cardRegion().getByText('Expired export')).not.toBeInTheDocument()
  await expect.element(announcement()).toHaveTextContent('')
  await page.viewport(1280, 800)
})

it('does not advance on a failed or filtered-empty next page, and can still reach a later page', async () => {
  await page.viewport(1280, 800)
  const current = [
    createResult({ app_name: 'First' }),
    createResult({ task_id: retryId, app_name: 'Second' }),
    createResult({ task_id: v4(), app_name: 'Third' }),
  ]
  const later = createResult({ task_id: v4(), app_name: 'Later' })
  let fail = true
  resultApi().get.mockImplementation(({ query }) => {
    if (!query.offset) return { results: current, next_offset: 3, has_active: false }
    if (query.offset === 3) {
      if (fail) throw apiError({ status: 503, message: 'Temporary outage' })
      return { results: [], next_offset: 6, has_active: false }
    }
    return { results: [later], next_offset: null, has_active: false }
  })
  await renderConsole()
  const viewMore = cardRegion().getByRole('button', { name: 'VIEW MORE' })
  await page.getByRole('button', { name: 'Workspace control' }).click()
  for (let i = 0; i < 7; i++) await userEvent.tab()
  await expect.element(viewMore).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect
    .poll(() => resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3).length, {
      timeout: 3000,
    })
    .toBe(2)
  await expect.element(viewMore).toBeEnabled()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect.element(cardRegion().getByText('First')).toBeVisible()
  fail = false
  await viewMore.click()
  await expect
    .poll(() => resultApi().get.mock.calls.filter(([input]) => input.query.offset === 3).length)
    .toBe(3)
  await expect.element(viewMore).toBeEnabled()
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await expect.element(cardRegion().getByText('First')).toBeVisible()
  await viewMore.click()
  await expect.element(cardRegion().getByText('Later')).toBeVisible()
  await expect.element(cardRegion().getByText('First')).not.toBeInTheDocument()
  await expect.element(cardRegion().getByRole('button', { name: 'Download' })).toHaveFocus()
  await expect.element(announcement()).toHaveTextContent('')
  await cardRegion().getByRole('button', { name: 'Back' }).click()
  await expect.element(cardRegion().getByText('First')).toBeVisible()
})

it('keeps operations and export notifications separately reachable in the real Console stack', async () => {
  await page.viewport(1280, 800)
  resultsByScope.set(scopeKey(currentScope), [
    createResult(),
    createResult({ task_id: retryId }),
    createResult({ task_id: v4(), status: 'failed' }),
  ])
  fake.console.notification.get.mockResolvedValue({
    should_show: true,
    notifications: [
      {
        notification_id: 'notice-1',
        frequency: 'once',
        lang: 'en-US',
        title: 'Operations update',
        subtitle: 'Details',
        title_pic_url: '',
        body: JSON.stringify({
          main: 'Notice body',
          actions: [
            { action: 'close', action_name: 'dismiss', text: 'Dismiss notice', type: 'default' },
          ],
        }),
      },
    ],
  })
  await renderConsole(false, 'CLOUD')
  const title = page.getByText('Operations update')
  await expect.element(title).toBeVisible()
  await expect.element(cardRegion()).toBeVisible()
  const bounds = () => {
    const cards = cardRegion().element()
    const notice = Array.from(cards.parentElement!.children).find((child) =>
      child.contains(title.element()),
    )!
    return { cards: cards.getBoundingClientRect(), notice: notice.getBoundingClientRect() }
  }
  expect(bounds().cards.bottom).toBeLessThanOrEqual(bounds().notice.top)
  expect(cardRegion().getByRole('article').elements()).toHaveLength(3)
  await page.viewport(390, 550)
  await expect.poll(() => cardRegion().getByRole('article').elements().length).toBe(1)
  expect(bounds().cards.bottom).toBeLessThanOrEqual(bounds().notice.top)
  expect(bounds().notice.right).toBeLessThanOrEqual(390)
  await page.getByRole('button', { name: 'Dismiss notice' }).click()
  await expect.element(title).not.toBeInTheDocument()
  await expect.element(cardRegion()).toBeVisible()
})

it('announces new terminal results once without announcing initial history, pagination or a repeated read', async () => {
  const old = createResult({ app_name: 'Offline result' })
  resultsByScope.set(scopeKey(currentScope), [old])
  await renderConsole()
  await expect.element(cardRegion().getByText('Offline result')).toBeVisible()
  await expect.element(announcement()).toHaveTextContent('')
  const live = announcement().element()
  const failed = createResult({ task_id: retryId, app_name: 'New failure', status: 'failed' })
  resultsByScope.set(scopeKey(currentScope), [failed, old])
  announceOtherTab()
  await expect.element(announcement()).toHaveTextContent('Log export failed: New failure')
  expect(announcement().element()).toBe(live)
  const text = live.firstChild
  const reads = resultApi().get.mock.calls.length
  announceOtherTab()
  await expect.poll(() => resultApi().get.mock.calls.length).toBeGreaterThan(reads)
  expect(live.firstChild).toBe(text)
  const ready = createResult({ task_id: v4(), app_name: 'New completion' })
  resultsByScope.set(scopeKey(currentScope), [ready, failed, old])
  announceOtherTab()
  await expect.element(announcement()).toHaveTextContent('Log export ready: New completion')
  expect(live.firstChild).not.toBe(text)
  resultsByScope.set(scopeKey(currentScope), [])
  announceOtherTab()
  await expect.element(cardRegion()).not.toBeInTheDocument()
  await expect.element(announcement()).toHaveTextContent('')
})

it('restores keyboard focus after a dismissed card disappears without moving focus from another control', async () => {
  resultsByScope.set(scopeKey(currentScope), [
    createResult(),
    createResult({ task_id: retryId, status: 'failed' }),
  ])
  const pending = hold(resultActions().delete)
  await renderConsole()
  const other = page.getByRole('button', { name: 'Workspace control' })
  const close = readyCard().getByRole('button', { name: 'Close' })
  await other.click()
  await userEvent.tab()
  await userEvent.tab()
  await expect.element(close).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await pending.arrived
  await other.click()
  pending.release()
  await expect.element(readyCard()).not.toBeInTheDocument()
  await expect.element(other).toHaveFocus()
  await failedCard().getByRole('button', { name: 'Close' }).click()
  await expect.element(cardRegion()).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('link', { name: common['navigation.skipToMain'] }))
    .toHaveFocus()
})

it('downloads through the existing kind/workspace route, and consumes the card across tabs', async () => {
  const downloads = captureLogExportDownloads()
  resultsByScope.set(scopeKey(currentScope), [createResult({ kind: 'workflow' })])
  const pending = hold(resultActions().delete)
  await renderConsole()
  await readyCard().getByRole('button', { name: 'Download' }).click()
  await pending.arrived
  expect(downloads).toEqual([
    {
      href: `/log-exports/${TEST_WORKSPACE_ID}/workflow/${appId}/${taskId}`,
      target: null,
      rel: 'noopener noreferrer',
      frame: null,
    },
  ])
  await expect.element(readyCard()).toBeVisible()
  pending.release()
  await expect.element(readyCard()).not.toBeInTheDocument()
  expect(resultPage(currentScope)).toEqual([])
  finish('failed', retryId)
  announceOtherTab()
  await expect.element(failedCard()).toBeVisible()
  resultsByScope.set(scopeKey(currentScope), [])
  announceOtherTab()
  await expect.element(failedCard()).not.toBeInTheDocument()
})

it('keeps the ready card retryable without an error toast if consuming it after download fails', async () => {
  const downloads = captureLogExportDownloads()
  const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
  const pending = hold(resultActions().delete)
  resultsByScope.set(scopeKey(currentScope), [createResult()])
  await renderConsole()
  const download = readyCard().getByRole('button', { name: 'Download' })
  await download.click()
  await pending.arrived
  expect(downloads).toHaveLength(1)
  await expect.element(readyCard()).toBeVisible()
  pending.reject(apiError({ status: 503, message: 'Temporary outage' }))
  await expect.element(download).toBeEnabled()
  expect(errorToast).not.toHaveBeenCalled()
  await download.click()
  await expect.element(readyCard()).not.toBeInTheDocument()
  expect(downloads).toHaveLength(2)
})

it('does not start another download when consumption settles after switching workspaces', async () => {
  const downloads = captureLogExportDownloads()
  const pending = hold(resultActions().delete)
  resultsByScope.set(scopeKey(currentScope), [createResult()])
  resultsByScope.set(scopeKey({ workspace_id: secondWorkspace, account_id: logExportAccountId }), [
    createResult({ task_id: retryId, app_name: 'Other workspace' }),
  ])
  const { queryClient } = await renderConsole()
  await readyCard().getByRole('button', { name: 'Download' }).click()
  expect(await pending.arrived).toEqual({
    params: { export_kind: 'conversation', target_id: appId, task_id: taskId },
    query: currentScope,
  })
  expect(downloads).toHaveLength(1)
  seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'owner' })
  await expect.element(cardRegion().getByText('Other workspace')).toBeVisible()
  pending.release()
  await expect.poll(() => resultPage(currentScope)).toEqual([])
  await expect.poll(() => queryClient.isMutating()).toBe(0)
  expect(downloads).toHaveLength(1)
  await expect.element(cardRegion().getByText('Other workspace')).toBeVisible()
})

it('displays inclusive Agent custom and relative ends without changing other export kinds', async () => {
  await page.viewport(1280, 800)
  resultsByScope.set(scopeKey(currentScope), [
    createResult({ kind: 'agent', app_name: 'Custom', end: '2026-12-08T00:00:00Z' }),
    createResult({
      kind: 'agent',
      task_id: retryId,
      app_name: 'Relative',
      end: '2026-12-08T13:16:00Z',
    }),
    createResult({
      kind: 'workflow',
      task_id: v4(),
      app_name: 'Workflow',
      end: '2026-12-08T13:16:00Z',
    }),
  ])
  await renderConsole()
  await expect
    .element(cardRegion().getByRole('article').nth(0))
    .toMatchTextContent(/12\/7\/26, 11:59 PM/)
  await expect
    .element(cardRegion().getByRole('article').nth(1))
    .toMatchTextContent(/12\/8\/26, 1:15 PM/)
  await expect
    .element(cardRegion().getByRole('article').nth(2))
    .toMatchTextContent(/12\/8\/26, 1:16 PM/)
})

it('keeps a failed result on retry error and opens progress for a successful retry using its task ID', async () => {
  resultsByScope.set(scopeKey(currentScope), [createResult({ status: 'failed' })])
  await renderConsole()
  resultActions().post.mockRejectedValueOnce(apiError({ status: 503, message: 'Temporary outage' }))
  await failedCard().getByRole('button', { name: 'Try again' }).click()
  await expect.element(failedCard().getByRole('alert')).toBeVisible()
  await failedCard().getByRole('button', { name: 'Try again' }).click()
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
  expect(resultActions().post).toHaveBeenLastCalledWith({
    params: { export_kind: 'conversation', target_id: appId, task_id: taskId },
    query: currentScope,
  })
  await dialog().getByRole('button', { name: 'Close' }).last().click()
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect
    .element(page.getByRole('link', { name: common['navigation.skipToMain'] }))
    .toHaveFocus()
  finish('failed', retryId)
  await expect.element(failedCard()).toBeVisible()
  expect(resultPage(currentScope)[0]?.task_id).toBe(retryId)
})

it('returns keyboard focus to a remaining card when the retry opener is consumed', async () => {
  resultsByScope.set(scopeKey(currentScope), [
    createResult({ status: 'failed' }),
    createResult({ task_id: v4(), app_name: 'Other export' }),
  ])
  await renderConsole()
  await page.getByRole('button', { name: 'Workspace control' }).click()
  await userEvent.tab()
  await expect.element(failedCard().getByRole('button', { name: 'Try again' })).toHaveFocus()
  await userEvent.keyboard('{Enter}')
  await expect.element(dialog().getByText('Waiting to start…')).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(dialog()).not.toBeInTheDocument()
  await expect.element(readyCard().getByRole('button', { name: 'Download' })).toHaveFocus()
})

it('uses the active account and workspace after switching, and hides results after a role change', async () => {
  resultsByScope.set(scopeKey(currentScope), [createResult({ app_name: 'Original workspace' })])
  resultsByScope.set(scopeKey({ workspace_id: secondWorkspace, account_id: logExportAccountId }), [
    createResult({ task_id: retryId, app_name: 'Other workspace' }),
  ])
  resultsByScope.set(scopeKey({ workspace_id: secondWorkspace, account_id: secondAccount }), [
    createResult({ task_id: v4(), app_name: 'Other account' }),
  ])
  const { queryClient } = await renderConsole()
  await expect.element(cardRegion().getByText('Original workspace')).toBeVisible()
  seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'owner' })
  await expect.element(cardRegion().getByText('Other workspace')).toBeVisible()
  await expect.element(cardRegion().getByText('Original workspace')).not.toBeInTheDocument()
  seedAccountProfileQuery(queryClient, { id: secondAccount, timezone: 'UTC' })
  await expect.element(cardRegion().getByText('Other account')).toBeVisible()
  await expect.element(cardRegion().getByText('Other workspace')).not.toBeInTheDocument()
  seedCurrentWorkspaceQuery(queryClient, { id: secondWorkspace, role: 'editor' })
  await expect.element(cardRegion()).not.toBeInTheDocument()
})
