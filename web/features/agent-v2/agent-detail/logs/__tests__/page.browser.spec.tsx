import type { AgentLogConversationItemResponse } from '@dify/contracts/api/console/agent/types.gen'
import { createSheetHandle, Sheet } from '@langgenius/dify-ui/sheet'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { initialWorkspaceSummary } from '@/context/app-context-defaults'
import { AgentPermission } from '@/features/agent-v2/acl'
import appLog from '@/i18n/locales/en-US/app-log.json'
import agentV2Zh from '@/i18n/locales/zh-Hans/agent-v-2.json'
import { consoleQuery } from '@/service/console'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppSiteFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import { AgentLogsTable } from '../components/logs-table'
import { AgentLogsPage } from '../page'
import { createLogsI18n, emptyLogs, emptySources, endUserId } from './log-fixtures'

vi.unmock('react-i18next')

const fake = setupFakeApi({
  console: {
    agent: {
      byAgentId: {
        get: () => createAgentFixture(),
        logSources: { get: () => emptySources },
        logs: {
          get: () => emptyLogs,
          byConversationId: { messages: { get: () => ({ ...emptyLogs, data: [] }) } },
        },
      },
    },
  },
})

it('keeps timestamps readable and reveals truncated agent log text without opening the detail', async () => {
  await page.viewport(1152, 600)
  const { wrapper: Providers } = createConsoleQueryWrapper({ accountProfile: { timezone: 'UTC' } })
  const title = 'Investigate the failed delivery and follow up with the customer about a refund'
  const source = 'Customer support for international orders'
  const onOpenChange = vi.fn()
  const logSheet = createSheetHandle<AgentLogConversationItemResponse>()
  const screen = await render(
    <Providers>
      <I18nextProvider i18n={await createLogsI18n()}>
        <Sheet handle={logSheet} onOpenChange={onOpenChange}>
          <AgentLogsTable
            agentId={TEST_AGENT_ID}
            logs={{
              ...emptyLogs,
              total: 1,
              data: [
                {
                  id: 'log-1',
                  conversation_id: 'conversation-1',
                  title,
                  end_user_id: endUserId,
                  source: {
                    type: 'webapp',
                    app_id: TEST_APP_ID,
                    id: `webapp:${TEST_APP_ID}`,
                    app_name: source,
                  },
                  status: 'success',
                  unread: true,
                  is_sub_agent: false,
                  message_count: 1,
                  user_rate: 0,
                  created_at: 1700000000,
                  updated_at: 1700000060,
                },
              ],
            }}
            isPending={false}
            isPlaceholderData={false}
            sort={{ field: 'created_at', order: 'desc' }}
            logSheet={logSheet}
            onRefresh={vi.fn()}
          />
        </Sheet>
      </I18nextProvider>
    </Providers>,
  )
  await expect
    .element(screen.getByRole('columnheader', { name: appLog['table.header.messageCount'] }))
    .toBeVisible()
  await expect.element(screen.getByRole('cell', { name: '0%' })).toBeVisible()
  await expect.element(screen.getByRole('cell', { name: 'N/A' })).toBeVisible()
  for (const time of ['11/14/2023 10:13:20 PM', '11/14/2023 10:14:20 PM']) {
    const timestamp = screen.getByText(time)
    await expect.element(timestamp).toBeVisible()
    expect(timestamp.element().scrollWidth).toBeLessThanOrEqual(timestamp.element().clientWidth)
    expect(timestamp.element().getBoundingClientRect().right).toBeLessThanOrEqual(window.innerWidth)
  }
  for (const value of [title, source, endUserId]) {
    const fullText = screen.getByText(value).nth(1)
    await expect.element(fullText).not.toBeInTheDocument()
    await screen.getByText(value).first().hover()
    await expect.element(fullText).toBeVisible()
  }
  expect(onOpenChange).not.toHaveBeenCalled()
})

// spec: agent-v2-conversation-runtime/distinguish-direct-runs-from-incoming-delegations
// spec: agent-v2-conversation-runtime/show-the-immediate-caller-in-a-nested-delegation
// spec: agent-v2-conversation-runtime/hide-an-unavailable-caller-name
it('marks delegated titles and shows the immediate caller only when available', async () => {
  const direct: AgentLogConversationItemResponse = {
    id: 'direct',
    conversation_id: 'direct',
    title: 'Agent Call context',
    is_sub_agent: false,
    message_count: 1,
    unread: false,
    status: 'success',
  }
  const delegated = {
    ...direct,
    id: 'delegated',
    conversation_id: 'delegated',
    title: 'Review the delivery schedule for all outstanding orders',
    is_sub_agent: true,
    caller_agent_name: 'Reviewer',
  }
  const hidden = {
    ...delegated,
    id: 'hidden',
    conversation_id: 'hidden',
    title: 'Check inventory',
    caller_agent_name: null,
  }
  const onOpenChange = vi.fn()
  const logSheet = createSheetHandle<AgentLogConversationItemResponse>()
  const { wrapper: Providers } = createConsoleQueryWrapper()
  await render(
    <Providers>
      <I18nextProvider i18n={await createLogsI18n()}>
        <Sheet handle={logSheet} onOpenChange={onOpenChange}>
          <AgentLogsTable
            agentId={TEST_AGENT_ID}
            logs={{ ...emptyLogs, total: 3, data: [direct, delegated, hidden] }}
            isPending={false}
            isPlaceholderData={false}
            sort={{ field: 'created_at', order: 'desc' }}
            logSheet={logSheet}
            onRefresh={vi.fn()}
          />
        </Sheet>
      </I18nextProvider>
    </Providers>,
  )
  const directTitle = page.getByRole('button', { name: 'Agent Call context', exact: true })
  await expect.element(directTitle).toBeVisible()
  await expect.element(directTitle.getByRole('img')).not.toBeInTheDocument()
  const delegatedTitle = page.getByRole('button', { name: /Review the delivery/ })
  const marker = delegatedTitle.getByRole('img', { name: 'Called by Reviewer' })
  await expect.element(marker).toBeVisible()
  await marker.hover()
  await expect.element(page.getByText('Called by Reviewer', { exact: true })).toBeVisible()
  await delegatedTitle.click()
  expect(onOpenChange).toHaveBeenCalledWith(true, expect.anything())
  await userEvent.tab()
  await expect.element(page.getByText('Subagent conversation', { exact: true })).toBeVisible()
  await expect.element(page.getByRole('img', { name: 'Subagent conversation' })).toBeVisible()
})

// spec: agent-v2-conversation-runtime/display-a-localized-fallback-for-an-empty-task
it('localizes untitled delegations in the list and detail without naming hidden callers', async () => {
  await page.viewport(1200, 720)
  const delegated = (
    id: string,
    title: string | null,
    caller: string | null,
  ): AgentLogConversationItemResponse => ({
    id,
    conversation_id: id,
    title,
    caller_agent_name: caller,
    is_sub_agent: true,
    message_count: 1,
    status: 'success',
    unread: false,
  })
  const data = [
    delegated('019a0000-0000-7000-8000-000000000101', '  ', 'Planner'),
    delegated('019a0000-0000-7000-8000-000000000102', null, null),
    delegated('019a0000-0000-7000-8000-000000000103', 'Check delivery', 'Planner'),
  ]
  fake.console.agent.byAgentId.logs.get.mockReturnValue({ ...emptyLogs, total: data.length, data })
  const i18n = await createLogsI18n()
  i18n.addResourceBundle('zh-Hans', 'agentV2', agentV2Zh)
  const { wrapper: Providers } = createConsoleQueryWrapper()
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const screen = await render(
    <Providers>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <AgentLogsPage agentId={TEST_AGENT_ID} />
        </I18nextProvider>
      </UrlState>
    </Providers>,
  )

  await expect
    .element(screen.getByRole('button', { name: 'Check delivery Called by Planner' }))
    .toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'Subagent conversation' })).toBeVisible()
  await screen.getByRole('button', { name: 'Called by Planner', exact: true }).click()
  await expect.element(screen.getByRole('dialog', { name: 'Called by Planner' })).toBeVisible()
  await i18n.changeLanguage('zh-Hans')
  await expect.element(screen.getByRole('dialog', { name: '由 Planner 调用' })).toBeVisible()
})

function mockPaginatedLogs(titles: string[]) {
  const logs = titles.map((title, index) => ({
    id: `log-${index}`,
    conversation_id: `conversation-${index}`,
    title,
    is_sub_agent: false,
    message_count: 1,
    status: 'success' as const,
    unread: false,
  }))
  return fake.console.agent.byAgentId.logs.get.mockImplementation(({ query }) => {
    const { page: currentPage = 1, limit = 10, keyword = '' } = query ?? {}
    const matches = logs.filter((log) => log.title.includes(keyword))
    return {
      page: currentPage,
      limit,
      total: matches.length,
      has_more: currentPage * limit < matches.length,
      data: matches.slice((currentPage - 1) * limit, currentPage * limit),
    }
  })
}

it('retries the filtered page and keeps its rows and pagination visible if a refresh fails', async () => {
  const list = mockPaginatedLogs([
    ...Array.from({ length: 10 }, (_, index) => `Order #${index + 1}`),
    ...Array.from({ length: 11 }, (_, index) => `Refund #${index + 1}`),
  ])
  const unavailable = () => apiError({ status: 503, message: 'Service unavailable' })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const screen = await render(
    <Providers>
      <UrlState>
        <I18nextProvider i18n={await createLogsI18n()}>
          <AgentLogsPage agentId={TEST_AGENT_ID} />
        </I18nextProvider>
      </UrlState>
    </Providers>,
  )
  await screen.getByRole('searchbox', { name: 'Search logs' }).fill('Refund')
  const firstRow = screen.getByRole('button', { name: 'Refund #1' })
  const lastRow = screen.getByRole('button', { name: 'Refund #11' })
  await expect.element(firstRow).toBeVisible()

  list.mockRejectedValueOnce(unavailable())
  await screen.getByRole('button', { name: 'Next page' }).click()
  const table = screen.getByRole('table')
  const failure = table.getByRole('alert')
  const retry = table.getByRole('button', { name: 'Retry' })
  await expect.element(failure).toHaveTextContent(appLog.loadFailed)
  await expect.element(firstRow).not.toBeInTheDocument()
  await retry.click()
  await expect.element(lastRow).toBeVisible()
  await expect.element(failure).not.toBeInTheDocument()

  list.mockRejectedValueOnce(unavailable())
  await queryClient.refetchQueries({
    queryKey: consoleQuery.agent.byAgentId.logs.get.key(),
    type: 'active',
  })
  await expect.element(failure).toBeVisible()
  await expect.element(lastRow).toBeVisible()
  await expect.element(screen.getByRole('button', { name: 'Previous page' })).toBeEnabled()
  await expect.element(screen.getByRole('button', { name: 'Next page' })).toBeDisabled()
  await retry.click()
  await expect.element(failure).not.toBeInTheDocument()
  await expect.element(lastRow).toBeVisible()
})

it('keeps rows and pagination reachable in a short desktop panel', async () => {
  await page.viewport(1200, 220)
  mockPaginatedLogs(Array.from({ length: 20 }, (_, index) => `Conversation ${index + 1}`))
  const { wrapper: Providers } = createConsoleQueryWrapper()
  const { wrapper: UrlState } = createNuqsTestWrapper()
  const screen = await render(
    <Providers>
      <UrlState>
        <I18nextProvider i18n={await createLogsI18n()}>
          <div className="h-dvh">
            <AgentLogsPage agentId={TEST_AGENT_ID} />
          </div>
        </I18nextProvider>
      </UrlState>
    </Providers>,
  )
  const next = screen.getByRole('button', { name: 'Next page' })
  await expect.element(next).toBeEnabled()
  await userEvent.wheel(screen.getByRole('heading', { level: 1 }), {
    delta: { y: window.innerHeight },
  })
  await expect.element(next).toBeInViewport({ ratio: 1 })
  await expect
    .element(screen.getByRole('button', { name: 'Conversation 2' }))
    .toBeInViewport({ ratio: 1 })
  const table = screen.getByRole('region', { name: 'Logs' }).element()
  table.scrollTop = table.scrollHeight
  expect(table.scrollTop).toBeGreaterThan(0)
  await next.click()
  await expect
    .element(screen.getByRole('button', { name: 'Conversation 11' }))
    .toBeInViewport({ ratio: 1 })
})

it('keeps headers and pagination in place while scrolling a narrow log table', async () => {
  await page.viewport(320, 256)
  const agent = fake.console.agent.byAgentId
  agent.get.mockResolvedValue(createAgentFixture({ site: createAppSiteFixture() }))
  mockPaginatedLogs([
    ...Array.from({ length: 10 }, (_, index) => `Conversation ${index + 1}`),
    'Last log',
  ])
  const i18n = await createLogsI18n()
  const { queryClient } = createConsoleQueryWrapper({ currentWorkspace: initialWorkspaceSummary })
  const { wrapper: UrlState } = createNuqsTestWrapper()

  onTestFinished(() => queryClient.clear())
  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <div style={{ width: 224, height: 256 }}>
            <AgentLogsPage agentId={TEST_AGENT_ID} />
          </div>
        </I18nextProvider>
      </UrlState>
    </QueryClientTestProvider>,
  )

  const firstLog = screen.getByRole('button', { name: 'Conversation 1' })
  await expect.element(firstLog).toBeVisible()
  await expect.element(screen.getByRole('heading', { level: 1, name: 'Logs' })).toBeVisible()
  await expect
    .element(screen.getByRole('link', { name: 'Learn more (opens in new tab)' }))
    .toHaveAttribute('href', 'https://docs.dify.ai/en/self-host/use-dify/monitor/logs')
  const tableViewport = screen.getByRole('region', { name: 'Logs' }).element()
  const search = screen.getByRole('searchbox', { name: 'Search logs' })
  const controls = [
    screen.getByRole('combobox', { name: 'Last 7 days' }),
    screen.getByRole('combobox', { name: 'Log source' }),
    screen.getByRole('combobox', { name: 'End user or account' }),
    search,
    screen.getByRole('button', { name: /Sort by:/ }),
  ]
  const bounds = tableViewport.getBoundingClientRect()
  const controlBounds = controls.map((control) => control.element().getBoundingClientRect())

  for (const rect of controlBounds) {
    expect(rect.left).toBeGreaterThanOrEqual(bounds.left - 1)
    expect(rect.right).toBeLessThanOrEqual(bounds.right + 1)
  }
  for (let index = 1; index < controlBounds.length; index++) {
    const previous = controlBounds[index - 1]!
    const current = controlBounds[index]!
    expect(current.left >= previous.right || current.top >= previous.bottom).toBe(true)
  }

  const pagination = screen.getByRole('navigation', { name: 'Pagination' })
  await expect.element(pagination).not.toBeInViewport()
  await userEvent.wheel(screen.getByRole('heading', { level: 1 }), {
    delta: { y: window.innerHeight * 2 },
  })
  await expect.element(pagination).toBeInViewport({ ratio: 1 })
  const sizes = pagination.getByRole('radiogroup', { name: 'Items per page' })
  await expect.element(pagination.getByRole('button', { name: /Edit page number/ })).toBeVisible()
  await expect.element(pagination.getByRole('list', { includeHidden: true })).not.toBeVisible()
  await expect.element(sizes.getByRole('radio', { name: '10' })).toBeChecked()
  await expect.element(sizes.getByRole('radio', { name: '50' })).toBeVisible()

  const header = screen.getByRole('columnheader', { name: /^title$/i })
  const cell = screen.getByRole('cell', { name: 'Conversation 3' })
  await expect.element(header).toBeVisible()
  await expect.element(cell).toBeVisible()
  const headerBefore = header.element().getBoundingClientRect()
  const paginationTop = pagination.element().getBoundingClientRect().top
  tableViewport.scrollTo(100, 80)
  expect(tableViewport.scrollTop).toBeGreaterThan(0)
  const headerAfter = header.element().getBoundingClientRect()
  expect(headerAfter.top).toBeCloseTo(headerBefore.top)
  expect(headerAfter.left).toBeLessThan(headerBefore.left)
  expect(headerAfter.left).toBeCloseTo(cell.element().getBoundingClientRect().left)
  expect(pagination.element().getBoundingClientRect().top).toBe(paginationTop)

  await pagination.getByRole('button', { name: 'Next page' }).click()
  const lastLog = screen.getByRole('button', { name: 'Last log' })
  await expect.element(lastLog).toBeVisible()
  await expect.element(firstLog).not.toBeInTheDocument()
  await sizes.getByRole('radio', { name: '25' }).click()
  await expect.element(firstLog).toBeVisible()
  await expect.element(lastLog).toBeVisible()
  await expect.element(sizes.getByRole('radio', { name: '25' })).toBeChecked()

  await search.fill('Conversation')
  await expect.element(lastLog).not.toBeInTheDocument()
  await expect.element(firstLog).toBeVisible()
  await expect.element(pagination).not.toBeInTheDocument()
  await search.fill('missing')
  const title = screen.getByText(appLog['table.empty.element.title'])
  await expect.element(title).toBeVisible()
  await expect.element(screen.getByText(appLog['table.empty.element.agent'])).toBeVisible()
  await expect.element(screen.getByText(appLog['table.empty.element.filters'])).toBeVisible()
  await expect.element(pagination).not.toBeInTheDocument()
  const emptyBounds = title.element().getBoundingClientRect()
  const viewportBounds = tableViewport.getBoundingClientRect()
  expect(emptyBounds.left).toBeGreaterThanOrEqual(viewportBounds.left)
  expect(emptyBounds.right).toBeLessThanOrEqual(viewportBounds.right)

  const openApp = screen.getByRole('link', { name: /Open Web App/ })
  const access = screen.getByRole('link', { name: 'View all access methods' })
  await expect
    .element(openApp)
    .toHaveAttribute('href', 'https://apps.example.test/agent/site-token')
  await expect.element(access).toHaveAttribute('href', `/agents/${TEST_AGENT_ID}/access`)
  agent.get.mockResolvedValue(
    createAgentFixture({
      site: createAppSiteFixture(),
      permission_keys: [AgentPermission.LogManage],
    }),
  )
  await queryClient.invalidateQueries({
    queryKey: consoleQuery.agent.byAgentId.get.queryKey({
      input: { params: { agent_id: TEST_AGENT_ID } },
    }),
  })
  await expect.element(openApp).not.toBeInTheDocument()
  await expect.element(access).not.toBeInTheDocument()
  await expect.element(title).toBeVisible()
})
