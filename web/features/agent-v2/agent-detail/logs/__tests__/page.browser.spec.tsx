import type {
  AgentLogListResponse,
  AgentLogSourceListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { CapturedLogExportDownload } from '@/features/log-export/__tests__/test-helpers'
import { Drawer } from '@langgenius/dify-ui/drawer'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { initialWorkspaceSummary } from '@/context/app-context-defaults'
import { AgentPermission } from '@/features/agent-v2/acl'
import {
  captureLogExportDownloads,
  clearLogExportSubmissionStorage,
  expectedAutoLogExportDownload,
  logExportAccountId,
  logExportResultDismissHandlers,
} from '@/features/log-export/__tests__/test-helpers'
import agentV2 from '@/i18n/locales/en-US/agent-v-2.json'
import appLog from '@/i18n/locales/en-US/app-log.json'
import common from '@/i18n/locales/en-US/common.json'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { TEST_AGENT_ID, TEST_APP_ID, TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createAppSiteFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AgentLogsTable } from '../components/logs-table'
import { AgentLogsPage } from '../page'

vi.unmock('react-i18next')

const emptyLogs: AgentLogListResponse = {
  data: [],
  has_more: false,
  limit: 10,
  page: 1,
  total: 0,
}

const emptySources: AgentLogSourceListResponse = { data: [], groups: [] }
const endUserId = '318c3264-a6bc-4e08-ade7-5537a5fa5e49'
const accountId = 'd0cf95f6-d61e-45c0-baf0-70eae7bdbf68'
const exportTaskId = '41d982c1-6581-44c9-ae35-b6a7365aa446'

let downloadRequests: CapturedLogExportDownload[]

beforeEach(() => {
  clearLogExportSubmissionStorage(TEST_WORKSPACE_ID, 'agent', TEST_AGENT_ID)
  downloadRequests = captureLogExportDownloads()
})

const fake = setupFakeApi({
  console: {
    features: { get: () => createFeaturesFixture() },
    systemFeatures: { get: () => createSystemFeaturesFixture() },
    workspaces: {
      current: {
        summary: { get: () => initialWorkspaceSummary },
        logExports: logExportResultDismissHandlers,
      },
    },
    agent: {
      byAgentId: {
        get: () => createAgentFixture({ name: 'Agent log export test' }),
        logSources: { get: () => emptySources },
        logs: {
          get: () => emptyLogs,
          identityOptions: {
            get: () => ({
              data: [
                { id: endUserId, label: 'customer-001', source: 'end-user' },
                { id: accountId, label: 'operator-001', source: 'account' },
              ],
            }),
          },
        },
        logExports: {
          latest: { get: () => ({ task: null }) },
          preview: { get: () => ({ counts: { log_count: 1, row_count: 3 } }) },
          byTaskId: {
            get: () => ({ task_id: exportTaskId, status: 'ready', estimated_rows: 3 }),
          },
          post: () => ({ task_id: exportTaskId, status: 'pending', estimated_rows: 3 }),
        },
      },
    },
  },
})

async function createLogsI18n() {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { agentV2, appLog, common } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  return i18n
}

it('keeps timestamps readable and reveals truncated agent log text without opening the detail', async () => {
  await page.viewport(1152, 600)
  const { wrapper: Providers } = createConsoleQueryWrapper({ accountProfile: { timezone: 'UTC' } })
  const title = 'Investigate the failed delivery and follow up with the customer about a refund'
  const source = 'Customer support for international orders'
  const onOpenLog = vi.fn()
  const screen = await render(
    <Providers>
      <I18nextProvider i18n={await createLogsI18n()}>
        <Drawer>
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
            onOpenLog={onOpenLog}
          />
        </Drawer>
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
  expect(onOpenLog).not.toHaveBeenCalled()
})

function mockPaginatedLogs(titles: string[]) {
  const logs = titles.map((title, index) => ({
    id: `log-${index}`,
    conversation_id: `conversation-${index}`,
    title,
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
  const table = screen.getByRole('region', { name: 'Logs' }).last().element()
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

  try {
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
    const section = screen.getByRole('region', { name: 'Logs' }).first().element()
    const panel = section.firstElementChild as HTMLElement
    const search = screen.getByRole('searchbox', { name: 'Search logs' })
    const controls = [
      screen.getByRole('combobox', { name: 'Last 7 days' }),
      screen.getByRole('combobox', { name: 'Log source' }),
      screen.getByRole('combobox', { name: 'End user or account' }),
      search,
      screen.getByRole('button', { name: /Sort by:/ }),
    ]
    const bounds = panel.getBoundingClientRect()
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

    expect(panel.scrollHeight).toBeGreaterThan(panel.clientHeight)
    panel.scrollTop = panel.scrollHeight
    expect(panel.scrollTop).toBeGreaterThan(0)
    const pagination = screen.getByRole('navigation', { name: 'Pagination' })
    const sizes = pagination.getByRole('radiogroup', { name: 'Items per page' })
    await expect.element(pagination.getByRole('button', { name: /Edit page number/ })).toBeVisible()
    await expect.element(pagination.getByRole('list', { includeHidden: true })).not.toBeVisible()
    await expect.element(sizes.getByRole('radio', { name: '10' })).toBeChecked()
    await expect.element(sizes.getByRole('radio', { name: '50' })).toBeVisible()

    const tableViewport = screen.getByRole('region', { name: 'Logs' }).last().element()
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
  } finally {
    queryClient.clear()
    await page.viewport(1280, 720)
  }
})

it('preserves both identity types when editing log sources in the list and export', async () => {
  const logs: AgentLogListResponse['data'] = [
    {
      id: 'account-log',
      conversation_id: 'account-log',
      account_id: accountId,
      message_count: 1,
      unread: false,
      status: 'success',
    },
    {
      id: 'end-user-log',
      conversation_id: 'end-user-log',
      end_user_id: endUserId,
      message_count: 1,
      unread: false,
      status: 'success',
    },
  ]
  const { logs: logApi, logExports: exportApi, logSources } = fake.console.agent.byAgentId
  const sourceAppId = '61a8b861-3590-4180-b489-582ce838c8d9'
  const source = {
    id: `webapp:${sourceAppId}`,
    type: 'webapp' as const,
    app_id: sourceAppId,
    app_name: 'Customer portal',
  }
  const workflow = {
    id: `workflow:${TEST_APP_ID}`,
    type: 'workflow' as const,
    app_id: TEST_APP_ID,
    app_name: 'Ticket routing',
  }
  logSources.get.mockResolvedValue({
    data: [source, workflow],
    groups: [
      { type: 'webapp', label: 'Webapp', sources: [source] },
      { type: 'workflow', label: 'Workflow', sources: [workflow] },
    ],
  })
  logApi.get.mockImplementation(({ query }) => {
    const endUserIds = query?.end_user_ids ?? []
    const accountIds = query?.account_ids ?? []
    const data =
      endUserIds.length || accountIds.length
        ? logs.filter(
            ({ end_user_id, account_id }) =>
              endUserIds.includes(end_user_id ?? '') || accountIds.includes(account_id ?? ''),
          )
        : logs
    return { ...emptyLogs, data, total: data.length } satisfies AgentLogListResponse
  })
  const workspace = { ...initialWorkspaceSummary, id: TEST_WORKSPACE_ID, role: 'owner' } as const
  fake.console.workspaces.current.summary.get.mockResolvedValue(workspace)
  const i18n = await createLogsI18n()
  const { queryClient } = createConsoleQueryWrapper({
    accountProfile: { id: logExportAccountId, timezone: 'UTC' },
    systemFeatures: { deployment_edition: 'COMMUNITY' },
    currentWorkspace: workspace,
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()

  try {
    const screen = await render(
      <QueryClientTestProvider queryClient={queryClient}>
        <UrlState>
          <I18nextProvider i18n={i18n}>
            <AgentLogsPage agentId={TEST_AGENT_ID} />
          </I18nextProvider>
        </UrlState>
      </QueryClientTestProvider>,
    )
    const exportButton = screen.getByRole('button', { name: 'Export logs' })
    await expect.element(exportButton).toBeVisible()
    await expect.element(screen.getByRole('cell', { name: accountId })).toBeVisible()
    const identityFilter = screen.getByRole('combobox', { name: 'End user or account' })
    await identityFilter.click()
    const search = screen.getByRole('combobox', { name: 'Search', exact: true })
    await search.fill('001')
    await screen.getByRole('option', { name: 'customer-001 · End user' }).click()
    await expect.element(search).toHaveValue('001')
    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('cell', { name: accountId })).not.toBeInTheDocument()
    await identityFilter.click()
    await expect.element(search).toHaveValue('')
    await screen.getByRole('option', { name: `${accountId} · Account` }).click()
    await userEvent.keyboard('{Escape}')
    const identities = { end_user_ids: [endUserId], account_ids: [accountId] }
    await screen.getByRole('combobox', { name: 'Last 7 days' }).click()
    await page.getByRole('option', { name: 'All time' }).click()
    const listSource = screen.getByRole('combobox', { name: 'Log source' })
    await listSource.click()
    const picker = page.getByRole('dialog', { name: 'Log source' })
    await picker.getByRole('option', { name: workflow.app_name }).click()
    await picker.getByRole('option', { name: source.app_name }).click()
    await expect.element(listSource).toHaveTextContent('2 selected')
    await expect
      .element(picker.getByRole('checkbox', { name: 'Select All' }))
      .not.toBeInTheDocument()
    await picker.getByRole('button', { name: 'Remove Ticket routing' }).click()
    await expect.element(listSource).toHaveTextContent(source.app_name)
    await userEvent.keyboard('{Escape}')
    const listQuery = () => logApi.get.mock.lastCall?.[0].query
    await expect.poll(listQuery).toMatchObject({ ...identities, sources: [source.id] })
    expect(listQuery()).not.toHaveProperty('start')
    expect(listQuery()).not.toHaveProperty('end')
    const listFilters = listQuery()
    await exportButton.click()

    const dialog = screen.getByRole('dialog', { name: 'Export logs' })
    await expect.element(dialog.getByRole('status')).toHaveTextContent('1 log · 3 CSV rows')
    const previewQuery = () => exportApi.preview.get.mock.lastCall?.[0].query
    expect(previewQuery()).toMatchObject({
      ...identities,
      sources: [source.id],
    })
    expect(previewQuery()).not.toHaveProperty('start')
    expect(previewQuery()).not.toHaveProperty('end')
    const timeRange = dialog.getByRole('combobox', { name: 'Time range' })
    await expect.element(timeRange).toHaveTextContent('All time')

    await timeRange.click()
    await page.getByRole('option', { name: 'Last 7 days' }).click()
    await expect.element(timeRange).toHaveTextContent('Last 7 days')
    await expect.poll(previewQuery).toMatchObject({
      ...identities,
      sources: [source.id],
      start: expect.any(String),
      end: expect.any(String),
    })

    const sourceFilter = dialog.getByRole('combobox', { name: 'Log source' })
    await dialog.getByRole('button', { name: 'Clear Log source' }).click()
    await expect.element(sourceFilter).toHaveTextContent('All')
    await expect.poll(previewQuery).not.toHaveProperty('sources')
    expect(listQuery()).toEqual(listFilters)
    expect(exportApi.post).not.toHaveBeenCalled()

    await dialog.getByRole('button', { name: 'Export as CSV' }).click()
    await expect
      .poll(() => exportApi.post.mock.lastCall?.[0].body)
      .toMatchObject({
        ...identities,
        estimated_rows: 3,
      })
    const download = dialog.getByRole('link', { name: 'try downloading it again' })
    await expect.element(download).toBeVisible()
    await expect
      .poll(() => downloadRequests)
      .toEqual([
        expectedAutoLogExportDownload(
          `/log-exports/${TEST_WORKSPACE_ID}/agent/${TEST_AGENT_ID}/${exportTaskId}`,
        ),
      ])
    await expect
      .element(download)
      .toHaveAttribute(
        'href',
        `/log-exports/${TEST_WORKSPACE_ID}/agent/${TEST_AGENT_ID}/${exportTaskId}`,
      )
    expect(exportApi.byTaskId.get.mock.lastCall?.[0].params).toEqual({
      agent_id: TEST_AGENT_ID,
      task_id: exportTaskId,
    })

    await dialog.getByRole('button', { name: 'Close', exact: true }).last().click()
    await screen.getByRole('button', { name: 'Clear Log source' }).click()
    await expect.element(listSource).toHaveFocus()
    await expect.element(listSource).toHaveTextContent('Source')
    await expect.element(identityFilter).toHaveTextContent('2 selected')
    exportApi.latest.get.mockResolvedValue({
      task: {
        task_id: exportTaskId,
        status: 'ready',
        estimated_rows: 3,
        expires_at: null,
        identity_labels: [],
        filters: {
          start: '2026-11-26T00:00:00Z',
          end: '2026-12-03T00:00:00Z',
          sources: [],
          end_user_ids: [],
          account_ids: [],
        },
      },
    })
    await exportButton.click()
    const lastExport = dialog.getByRole('group', { name: 'Last export' })
    await expect.element(lastExport.getByText(/Dec 2, 2026/)).toBeVisible()
    await expect.element(lastExport.getByText(/Dec 3, 2026/)).not.toBeInTheDocument()
  } finally {
    queryClient.clear()
  }
})

it('falls back to the default date preset when Cloud custom dates become unavailable', async () => {
  const paidPlan = createFeaturesFixture({ billing: { subscription: { plan: 'professional' } } })
  const workspace = { ...initialWorkspaceSummary, id: TEST_WORKSPACE_ID, role: 'owner' as const }
  fake.console.features.get.mockResolvedValue(paidPlan)
  fake.console.workspaces.current.summary.get.mockResolvedValue(workspace)
  const i18n = await createLogsI18n()
  const { queryClient } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
    currentWorkspace: workspace,
    features: paidPlan,
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()

  try {
    const screen = await render(
      <QueryClientTestProvider queryClient={queryClient}>
        <UrlState>
          <I18nextProvider i18n={i18n}>
            <AgentLogsPage agentId={TEST_AGENT_ID} />
          </I18nextProvider>
        </UrlState>
      </QueryClientTestProvider>,
    )
    await screen.getByRole('combobox', { name: 'Last 7 days' }).click()
    await screen.getByRole('option', { name: 'Custom' }).click()
    await expect.element(screen.getByRole('combobox', { name: 'Custom' })).toBeVisible()

    fake.console.features.get.mockResolvedValue(
      createFeaturesFixture({ billing: { subscription: { plan: 'sandbox' } } }),
    )
    await queryClient.invalidateQueries({ queryKey: consoleQuery.features.get.queryKey() })
    await screen.getByRole('combobox', { name: 'Last 7 days' }).click()
    await expect.element(screen.getByRole('option', { name: 'Last 30 days' })).toBeVisible()
    await expect.element(screen.getByRole('option', { name: 'Custom' })).not.toBeInTheDocument()
    await userEvent.keyboard('{Escape}')

    await screen.getByRole('button', { name: 'Export logs' }).click()
    const dialog = screen.getByRole('dialog', { name: 'Export logs' })
    await expect.element(dialog.getByText(appLog['export.upgradeTitle'])).toBeVisible()
    await expect.element(dialog.getByRole('button', { name: 'Export as CSV' })).toBeDisabled()
    const exportRange = dialog.getByRole('combobox', { name: 'Time range' })
    await expect.element(exportRange).toHaveTextContent('Last 7 days')
    await exportRange.click()
    await expect.element(page.getByRole('option', { name: 'Last 30 days' })).toBeVisible()
    await expect.element(page.getByRole('option', { name: 'Custom' })).not.toBeInTheDocument()
    const { logExports } = fake.console.agent.byAgentId
    expect(logExports.latest.get).not.toHaveBeenCalled()
    expect(logExports.preview.get).not.toHaveBeenCalled()
    expect(logExports.post).not.toHaveBeenCalled()
  } finally {
    queryClient.clear()
  }
})
