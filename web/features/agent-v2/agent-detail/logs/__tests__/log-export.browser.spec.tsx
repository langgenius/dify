import type {
  AgentLogDeletionSelection,
  AgentLogListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { CapturedLogExportDownload } from '@/features/log-export/__tests__/test-helpers'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { initialWorkspaceSummary } from '@/context/app-context-defaults'
import { deletionTask } from '@/features/log-deletion/__tests__/fixtures'
import {
  captureLogExportDownloads,
  clearLogExportSubmissionStorage,
  expectedLogExportDownload,
  logExportAccountId,
  logExportResultDismissHandlers,
  mockLogExportDownloadHref,
  mockLogExportDownloadUrlResponse,
} from '@/features/log-export/__tests__/test-helpers'
import appLog from '@/i18n/locales/en-US/app-log.json'
import { consoleQuery } from '@/service/console'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { TEST_AGENT_ID, TEST_APP_ID, TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { setupFakeApi } from '@/test/fake-api'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import { AgentLogsPage } from '../page'
import { createLogsI18n, emptyLogs, emptySources, endUserId } from './log-fixtures'

vi.unmock('react-i18next')

const accountId = 'd0cf95f6-d61e-45c0-baf0-70eae7bdbf68'
const exportTaskId = '41d982c1-6581-44c9-ae35-b6a7365aa446'
const deletionPreview = {
  target_name: 'Support Agent',
  preview_id: 'd25599b4-d09f-4c3e-a7b3-90965dfdcced',
  log_count: 2,
  row_count: 11,
}
const deletionFilters: AgentLogDeletionSelection = {
  log_kind: 'agent',
  start: '2026-11-17T12:34:00.000Z',
  end: '2026-11-24T12:34:59.999999Z',
  end_user_ids: [endUserId],
  account_ids: [accountId],
}
const pendingDeletion = deletionTask(deletionFilters)

const sourceAppId = '61a8b861-3590-4180-b489-582ce838c8d9'
const source = {
  id: `webapp:${sourceAppId}`,
  type: 'webapp' as const,
  app_id: sourceAppId,
  app_name: 'Customer portal',
}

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
        logDeletions: {
          latest: { get: () => ({ task: null }) },
          preview: { post: () => deletionPreview },
          post: () => pendingDeletion,
          byTaskId: {
            get: () => ({
              ...pendingDeletion,
              status: 'processing',
              started_at: pendingDeletion.created_at,
              deleted_log_count: 1,
              deleted_row_count: 6,
            }),
          },
        },
        logExports: {
          latest: { get: () => ({ task: null }) },
          preview: { get: () => ({ counts: { log_count: 1, row_count: 3 } }) },
          byTaskId: {
            get: () => ({ task_id: exportTaskId, status: 'ready', estimated_rows: 3 }),
            downloadUrl: {
              post: ({ params }) =>
                mockLogExportDownloadUrlResponse('agent', params.agent_id, params.task_id),
            },
          },
          post: () => ({ task_id: exportTaskId, status: 'pending', estimated_rows: 3 }),
        },
      },
    },
  },
})

async function renderOwnerLogs() {
  const workspace = { ...initialWorkspaceSummary, id: TEST_WORKSPACE_ID, role: 'owner' } as const
  fake.console.workspaces.current.summary.get.mockResolvedValue(workspace)
  const i18n = await createLogsI18n()
  const { queryClient } = createConsoleQueryWrapper({
    accountProfile: { id: logExportAccountId, timezone: 'UTC' },
    systemFeatures: { deployment_edition: 'COMMUNITY' },
    currentWorkspace: workspace,
  })
  const { wrapper: UrlState } = createNuqsTestWrapper()

  const screen = await render(
    <QueryClientTestProvider queryClient={queryClient}>
      <UrlState>
        <I18nextProvider i18n={i18n}>
          <AgentLogsPage agentId={TEST_AGENT_ID} />
        </I18nextProvider>
      </UrlState>
    </QueryClientTestProvider>,
  )
  return { screen, queryClient }
}

it('preserves both identity types when editing log sources in the list and export', async () => {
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
      end_user_session_id: 'customer-001',
      is_sub_agent: false,
      message_count: 1,
      unread: false,
      status: 'success',
    },
  ]
  const { logs: logApi, logExports: exportApi, logSources } = fake.console.agent.byAgentId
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
  const { screen, queryClient } = await renderOwnerLogs()
  try {
    const manageButton = screen.getByRole('button', { name: appLog['management.title'] })
    await expect.element(manageButton).toBeVisible()
    await expect.element(screen.getByRole('cell', { name: accountId })).toBeVisible()
    await expect.element(screen.getByRole('cell', { name: 'customer-001' })).toBeVisible()
    const identityFilter = screen.getByRole('combobox', { name: /^End user or account/ })
    await identityFilter.click()
    const customer = screen.getByRole('option', { name: 'customer-001 · End user' })
    await expect.element(customer).toBeVisible()
    const search = screen.getByRole('searchbox', { name: 'Search', exact: true })
    await search.fill('001')
    await expect
      .element(screen.getByRole('option', { name: 'operator-001 · Account' }))
      .toBeVisible()
    await customer.click()
    await expect.element(identityFilter).toHaveAccessibleName('End user or account customer-001')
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
    const listSource = screen.getByRole('combobox', { name: /^Log source/ })
    await listSource.click()
    const picker = page.getByRole('dialog', { name: 'Log source' })
    await picker.getByRole('option', { name: workflow.app_name }).click()
    await picker.getByRole('option', { name: source.app_name }).click()
    await expect.element(listSource).toHaveTextContent('2 selected')
    await expect.element(listSource).toHaveAccessibleName('Log source 2 selected')
    await picker.getByRole('option', { name: workflow.app_name }).click()
    await expect.element(listSource).toHaveTextContent(source.app_name)
    await userEvent.keyboard('{Escape}')
    const listQuery = () => logApi.get.mock.lastCall?.[0].query
    await expect.poll(listQuery).toMatchObject({ ...identities, sources: [source.id] })
    expect(listQuery()).not.toHaveProperty('start')
    expect(listQuery()).not.toHaveProperty('end')
    const listFilters = listQuery()
    await manageButton.click()

    const dialog = screen.getByRole('dialog', { name: appLog['management.title'] })
    await expect.element(dialog.getByRole('status')).toHaveTextContent('1 log · 3 CSV rows')
    const exportIdentity = dialog.getByRole('combobox', { name: 'End user or account' })
    await exportIdentity.click()
    await expect
      .element(page.getByRole('option', { name: 'customer-001 · End user' }))
      .toHaveAttribute('aria-selected', 'true')
    await expect.element(page.getByRole('searchbox', { name: 'Search', exact: true })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    await expect.element(exportIdentity).toHaveFocus()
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
    await sourceFilter.click()
    await page.getByRole('option', { name: source.app_name }).click()
    await userEvent.keyboard('{Escape}')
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
    const download = dialog.getByRole('button', { name: 'try downloading it again' })
    await expect.element(download).toBeVisible()
    const expectedDownload = expectedLogExportDownload(
      mockLogExportDownloadHref('agent', TEST_AGENT_ID, exportTaskId),
    )
    await expect.poll(() => downloadRequests).toEqual([expectedDownload])
    await download.click()
    await expect.poll(() => downloadRequests).toEqual([expectedDownload, expectedDownload])
    expect(exportApi.byTaskId.get.mock.lastCall?.[0].params).toEqual({
      agent_id: TEST_AGENT_ID,
      task_id: exportTaskId,
    })

    await dialog.getByRole('button', { name: 'Close', exact: true }).last().click()
    await listSource.click()
    await page.getByRole('option', { name: source.app_name }).click()
    await userEvent.keyboard('{Escape}')
    await expect.element(listSource).toHaveFocus()
    await expect.element(listSource).toHaveAccessibleName('Log source')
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
    await manageButton.click()
    const lastExport = dialog.getByRole('group', { name: 'Last export' })
    await expect.element(lastExport.getByText(/Dec 2, 2026/)).toBeVisible()
    await expect.element(lastExport.getByText(/Dec 3, 2026/)).not.toBeInTheDocument()
  } finally {
    queryClient.clear()
  }
})

// spec: app-log-deletion/resolve-unsupported-filters-before-preview
// spec: app-log-deletion/review-the-applicable-filters
it('previews Agent conversations for the selected identities without the list keyword or source', async () => {
  vi.useFakeTimers({ toFake: ['Date'], shouldAdvanceTime: true })
  vi.setSystemTime(new Date('2026-11-24T12:34:17Z'))
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const { logSources, logExports, logDeletions, logs } = fake.console.agent.byAgentId
  logSources.get.mockResolvedValue({
    data: [source],
    groups: [{ type: 'webapp', label: 'Webapp', sources: [source] }],
  })
  const { screen, queryClient } = await renderOwnerLogs()
  onTestFinished(() => queryClient.clear())
  const listSource = screen.getByRole('combobox', { name: /^Log source/ })
  await listSource.click()
  const picker = page.getByRole('dialog', { name: 'Log source' })
  await picker.getByRole('option', { name: source.app_name }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(listSource).toHaveTextContent(source.app_name)
  await screen.getByRole('combobox', { name: 'End user or account' }).click()
  await page.getByRole('searchbox', { name: 'Search', exact: true }).fill('001')
  await page.getByRole('option', { name: 'customer-001 · End user' }).click()
  await page.getByRole('option', { name: 'operator-001 · Account' }).click()
  await userEvent.keyboard('{Escape}')
  await screen.getByRole('searchbox', { name: 'Search logs' }).fill('refund')
  await expect
    .poll(() => logs.get.mock.lastCall?.[0].query)
    .toMatchObject({
      keyword: 'refund',
      sources: [source.id],
      end_user_ids: [endUserId],
      account_ids: [accountId],
    })

  await screen.getByRole('button', { name: appLog['management.title'] }).click()
  const dialog = screen.getByRole('dialog', { name: appLog['management.title'] })
  await expect.element(dialog.getByRole('tab', { name: 'Export' })).toBeVisible()
  expect(logDeletions.latest.get).not.toHaveBeenCalled()
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  // The Delete tab uses the same rolling interval as Export, even across a minute boundary.
  vi.setSystemTime(new Date('2026-11-24T12:35:17Z'))
  await dialog.getByRole('tab', { name: 'Delete' }).click()
  await expect.element(dialog.getByText(/2 conversations.*11 messages/)).toBeVisible()
  expect(logDeletions.latest.get).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: TEST_AGENT_ID },
  })
  expect(logDeletions.preview.post).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: TEST_AGENT_ID },
    body: { filters: deletionFilters },
  })
  await expect.element(dialog.getByText(appLog['deletion.agentScope'])).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('note')).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('combobox', { name: 'Log source' })).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('combobox', { name: 'Annotation status' }))
    .not.toBeInTheDocument()
  await expect.element(dialog.getByRole('combobox', { name: 'End user or account' })).toBeEnabled()

  await dialog.getByRole('tab', { name: 'Export' }).click()
  await expect
    .element(dialog.getByRole('combobox', { name: 'Log source' }))
    .toHaveTextContent(source.app_name)
  await expect
    .poll(() => logExports.preview.get.mock.lastCall?.[0].query?.sources)
    .toEqual([source.id])

  await dialog.getByRole('tab', { name: 'Delete' }).click()
  await dialog.getByRole('button', { name: appLog['deletion.deleteLogs'] }).click()
  const confirmation = page.getByRole('alertdialog', { name: appLog['deletion.confirmTitle'] })
  await expect.element(confirmation.getByText(appLog['deletion.agentScope'])).toBeVisible()
  await expect.element(confirmation.getByText(/customer-001.*operator-001/)).toBeVisible()
  await confirmation.getByRole('textbox').fill(deletionPreview.target_name)
  await confirmation.getByRole('button', { name: appLog['deletion.permanent'] }).click()
  await expect
    .element(dialog.getByRole('progressbar', { name: appLog['deletion.deleteLogs'] }))
    .toBeVisible()
  await expect.element(dialog.getByRole('status')).toMatchTextContent(appLog['deletion.processing'])
  await expect.element(dialog.getByText(/1 conversation.*6 messages/)).toBeVisible()
  expect(logDeletions.byTaskId.get.mock.lastCall?.[0].params).toEqual({
    agent_id: TEST_AGENT_ID,
    task_id: pendingDeletion.task_id,
  })
  expect(logDeletions.post).toHaveBeenCalledExactlyOnceWith({
    params: { agent_id: TEST_AGENT_ID },
    body: {
      preview_id: deletionPreview.preview_id,
      confirmation_name: deletionPreview.target_name,
    },
  })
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

    await screen.getByRole('button', { name: appLog['management.title'] }).click()
    const dialog = screen.getByRole('dialog', { name: appLog['management.title'] })
    await expect.element(dialog.getByText(appLog['export.upgradeTitle'])).toBeVisible()
    await expect.element(dialog.getByRole('button', { name: 'Export as CSV' })).toBeDisabled()
    const exportRange = dialog.getByRole('combobox', { name: 'Time range' })
    await expect.element(exportRange).toHaveTextContent('Last 7 days')
    await exportRange.click()
    await expect.element(page.getByRole('option', { name: 'Last 30 days' })).toBeVisible()
    await expect.element(page.getByRole('option', { name: 'Custom' })).not.toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    await dialog.getByRole('tab', { name: 'Delete' }).click()
    await expect.element(dialog.getByText(appLog['deletion.upgradeTitle'])).toBeVisible()
    await expect.element(dialog.getByRole('combobox')).not.toBeInTheDocument()
    const { logDeletions, logExports } = fake.console.agent.byAgentId
    expect(logDeletions.latest.get).toHaveBeenCalled()
    expect(logDeletions.preview.post).not.toHaveBeenCalled()
    expect(logExports.latest.get).not.toHaveBeenCalled()
    expect(logExports.preview.get).not.toHaveBeenCalled()
    expect(logExports.post).not.toHaveBeenCalled()
  } finally {
    queryClient.clear()
  }
})
