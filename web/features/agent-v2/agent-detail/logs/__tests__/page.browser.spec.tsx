import type {
  AgentLogListResponse,
  AgentLogSourceListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { CapturedLogExportDownload } from '@/features/log-export/__tests__/test-helpers'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { initialWorkspaceSummary } from '@/context/app-context-defaults'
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
import { TEST_AGENT_ID, TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { AgentLogsTable } from '../components/logs-table'
import { AgentLogsPage } from '../page'

vi.unmock('react-i18next')

const emptyLogs: AgentLogListResponse = {
  data: [],
  has_more: false,
  limit: 25,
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

// spec: agent-v2-conversation-runtime/distinguish-direct-runs-from-incoming-delegations
// spec: agent-v2-conversation-runtime/show-the-immediate-caller-in-a-nested-delegation
// spec: agent-v2-conversation-runtime/hide-an-unavailable-caller-name
it('marks delegated titles and shows the immediate caller only when available', async () => {
  const direct: AgentLogListResponse['data'][number] = {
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
  const onOpenLog = vi.fn()
  const i18n = await createLogsI18n()
  const { wrapper } = createConsoleQueryWrapper()
  await render(
    <I18nextProvider i18n={i18n}>
      <AgentLogsTable
        logs={[direct, delegated, hidden]}
        isPending={false}
        isError={false}
        isSuccess
        sort={{ field: 'created_at', order: 'desc' }}
        onOpenLog={onOpenLog}
        onRetry={vi.fn()}
      />
    </I18nextProvider>,
    { wrapper },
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
  expect(onOpenLog).toHaveBeenCalledExactlyOnceWith(delegated)
  await userEvent.tab()
  await expect.element(page.getByText('Subagent conversation', { exact: true })).toBeVisible()
  await expect.element(page.getByRole('img', { name: 'Subagent conversation' })).toBeVisible()
})

it('keeps log filters and pagination reachable at a 320 by 256 viewport', async () => {
  await page.viewport(320, 256)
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

    await expect.element(screen.getByText('No logs found')).toBeVisible()
    await expect
      .element(screen.getByRole('link', { name: 'Learn more (opens in new tab)' }))
      .toHaveAttribute('href', 'https://docs.dify.ai/en/self-host/use-dify/monitor/logs')
    const section = screen.getByRole('region', { name: 'Logs' }).first().element()
    const panel = section.firstElementChild as HTMLElement
    const controls = [
      screen.getByRole('combobox', { name: 'Last 7 days' }),
      screen.getByRole('combobox', { name: 'Log source' }),
      screen.getByRole('combobox', { name: 'End user or account' }),
      screen.getByRole('searchbox', { name: 'Search logs' }),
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

    const tableViewport = screen.getByRole('region', { name: 'Logs' }).last().element()
    const table = screen.getByRole('table').element()
    expect(table.getBoundingClientRect().width).toBeGreaterThan(tableViewport.clientWidth)
    tableViewport.scrollLeft = 100
    expect(tableViewport.scrollLeft).toBeGreaterThan(0)

    expect(panel.scrollHeight).toBeGreaterThan(panel.clientHeight)
    panel.scrollTop = panel.scrollHeight
    expect(panel.scrollTop).toBeGreaterThan(0)
    await expect.element(screen.getByRole('button', { name: /Edit page number/ })).toBeVisible()
    await expect.element(screen.getByRole('radiogroup', { name: 'Items per page' })).toBeVisible()
  } finally {
    queryClient.clear()
    await page.viewport(1280, 720)
  }
})

it('keeps identities selectable after narrowing the list and exports both selected types', async () => {
  const logs: AgentLogListResponse['data'] = [
    {
      id: 'account-log',
      conversation_id: 'account-log',
      account_id: accountId,
      is_sub_agent: false,
      message_count: 1,
      unread: false,
      status: 'success',
    },
    {
      id: 'end-user-log',
      conversation_id: 'end-user-log',
      end_user_id: endUserId,
      is_sub_agent: false,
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
  logSources.get.mockResolvedValue({
    data: [source],
    groups: [{ type: 'webapp', label: 'Webapp', sources: [source] }],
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
    await screen.getByRole('option', { name: 'customer-001' }).click()
    await expect.element(search).toHaveValue('001')
    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('cell', { name: accountId })).not.toBeInTheDocument()
    await identityFilter.click()
    await expect.element(search).toHaveValue('')
    await screen.getByRole('option', { name: accountId }).click()
    await userEvent.keyboard('{Escape}')
    const identities = { end_user_ids: [endUserId], account_ids: [accountId] }
    await screen.getByRole('combobox', { name: 'Last 7 days' }).click()
    await page.getByRole('option', { name: 'All time' }).click()
    await screen.getByRole('combobox', { name: 'Log source' }).click()
    await page.getByRole('option', { name: 'Customer portal' }).click()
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
