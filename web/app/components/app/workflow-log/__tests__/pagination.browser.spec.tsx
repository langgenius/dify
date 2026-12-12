import type { WorkflowAppLogPartialResponse } from '@dify/contracts/api/console/apps/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import Logs from '@/app/components/app/log'
import { logsStateCache } from '@/app/components/app/log/list-query'
import { APP_PAGE_LIMIT } from '@/config'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import WorkflowLogs from '../index'

// boundary: Use deterministic accessible labels without loading the app locale provider.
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

// boundary: Resolve the documentation link outside the application locale provider.
vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.test${path}`,
}))

const appId = '39fa5551-dc66-483f-9f30-44c178f75983'

beforeEach(() => logsStateCache.clear())
const customerId = 'bb51d8cd-33cc-4725-a138-986e55176833'
const createdAt = 1794951000

function pagination(query?: { page?: number; limit?: number }) {
  return { page: query?.page ?? 1, limit: query?.limit ?? APP_PAGE_LIMIT }
}

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        annotations: { count: { get: () => ({ count: 0 }) } },
        chatConversations: {
          get: ({ query }) => ({ ...pagination(query), data: [], total: 100, has_more: true }),
        },
        completionConversations: {
          get: ({ query }) => ({ ...pagination(query), data: [], total: 100, has_more: true }),
        },
        workflowAppLogs: {
          get: ({ query }) => {
            const params = pagination(query)
            const failed = query?.status === 'failed'
            const row: WorkflowAppLogPartialResponse = {
              id: 'log-1',
              created_at: createdAt,
              created_by_end_user: {
                id: customerId,
                type: 'service_api',
                is_anonymous: false,
                session_id: failed ? 'Failed run on page one' : `Workflow page ${params.page}`,
              },
            }
            return {
              ...params,
              data: failed && params.page !== 1 ? [] : [row],
              total: failed ? 1 : 100,
              has_more: !failed,
            }
          },
        },
      },
    },
  },
})

async function renderLogs(mode: 'workflow' | 'chat' | 'completion', searchParams = '') {
  await page.viewport(1200, 800)
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { timezone: 'UTC' },
    currentWorkspace: { role: 'editor' },
    systemFeatures: { deployment_edition: 'COMMUNITY' },
  })
  const { NavigationProvider } = createTestNavigation()
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    hasMemory: true,
    searchParams,
  })
  const appDetail = createAppDetailFixture({ id: appId, mode })
  const screen = await render(
    <NavigationProvider>
      <ConsoleProvider>
        <UrlState>
          {mode === 'workflow' ? (
            <WorkflowLogs appDetail={appDetail} />
          ) : (
            <Logs appDetail={appDetail} />
          )}
        </UrlState>
      </ConsoleProvider>
    </NavigationProvider>,
  )
  return { screen, onUrlUpdate }
}

it.each(['chat', 'completion'] as const)(
  'returns %s logs to the first page and removes the old page from the URL',
  async (mode) => {
    const { screen, onUrlUpdate } = await renderLogs(mode, '?page=3')
    const endpoints = fake.console.apps.byAppId
    const get =
      mode === 'chat' ? endpoints.chatConversations.get : endpoints.completionConversations.get
    await expect.element(screen.getByRole('radio', { name: '50' })).toBeVisible()
    expect(get.mock.lastCall?.[0].query).toMatchObject({ page: 3, limit: APP_PAGE_LIMIT })
    await screen.getByRole('radio', { name: '50' }).click()
    await expect.poll(() => get.mock.lastCall?.[0].query).toMatchObject({ page: 1, limit: 50 })
    await expect.poll(() => onUrlUpdate.mock.lastCall?.[0].searchParams.has('page')).toBe(false)
  },
)

it('returns workflow logs to the first page when changing page size', async () => {
  const { screen } = await renderLogs('workflow')
  const get = fake.console.apps.byAppId.workflowAppLogs.get
  await screen.getByRole('button', { name: 'common.pagination.next' }).click()
  await expect.element(screen.getByText('Workflow page 2')).toBeVisible()
  await screen.getByRole('radio', { name: '50' }).click()
  await expect.element(screen.getByText('Workflow page 1')).toBeVisible()
  expect(get.mock.lastCall?.[0].query).toMatchObject({ page: 1, limit: 50 })
})

it.each([false, true])(
  'loads failed workflow logs from page one (pagination while debouncing: %s)',
  async (paginate) => {
    const { screen } = await renderLogs('workflow')
    const get = fake.console.apps.byAppId.workflowAppLogs.get
    const next = screen.getByRole('button', { name: 'common.pagination.next' })
    await next.click()
    await expect.element(screen.getByText('Workflow page 2')).toBeVisible()

    await screen
      .getByRole('combobox', {
        name: 'appLog.table.header.status appLog.status.all',
      })
      .click()
    // Keep native Chromium input while explicitly controlling the app's 500ms debounce.
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      await page.getByRole('option', { name: 'appLog.status.failed' }).click()
      if (paginate) await next.click()

      expect(get.mock.calls.some(([input]) => input.query?.status === 'failed')).toBe(false)
      await vi.advanceTimersByTimeAsync(500)
    } finally {
      vi.useRealTimers()
    }

    await expect.element(screen.getByText('Failed run on page one')).toBeVisible()
    expect(get.mock.lastCall?.[0].query).toMatchObject({ page: 1, status: 'failed' })
    // The old-filter page-three request proves Next landed before the debounce committed.
    const pageThree = get.mock.calls.findIndex(
      ([input]) => input.query?.page === 3 && !input.query.status,
    )
    const filtered = get.mock.calls.findIndex(([input]) => input.query?.status === 'failed')
    expect(pageThree >= 0 && filtered > pageThree).toBe(paginate)
    expect(
      get.mock.calls.some(([input]) => input.query?.status === 'failed' && input.query.page !== 1),
    ).toBe(false)
  },
)
