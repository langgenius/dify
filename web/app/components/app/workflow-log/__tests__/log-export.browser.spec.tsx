import type {
  WorkflowAppLogPartialResponse,
  WorkflowLogExportLatestTaskResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CapturedLogExportDownload } from '@/features/log-export/__tests__/test-helpers'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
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
import { TEST_WORKSPACE_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'

const appId = '39fa5551-dc66-483f-9f30-44c178f75983'
const taskId = '419fd6d3-861f-4159-a7fe-7220fe78a5e2'
const endUserId = 'bb51d8cd-33cc-4725-a138-986e55176833'
const olderEndUserId = '16cb273d-77e1-4d68-9eb1-77febdaee097'
const accountId = '56af1661-03ee-4995-b3c8-4ff981ba39f7'
const activeDeletion = {
  ...deletionTask({
    log_kind: 'workflow',
    created_at__after: '2026-11-17T16:00:00.000Z',
    created_at__before: '2026-11-25T15:59:59.999999Z',
    end_user_ids: [],
    account_ids: [],
    status: 'succeeded',
  }),
  status: 'processing' as const,
  started_at: new Date().toISOString(),
  estimated_count: 7,
  deleted_log_count: 3,
  deleted_row_count: 3,
}
const log: WorkflowAppLogPartialResponse = {
  id: 'log-1',
  created_at: 1794951000,
  created_by_end_user: {
    id: endUserId,
    type: 'service_api',
    is_anonymous: false,
    session_id: 'customer-001',
  },
}
const logs: WorkflowAppLogPartialResponse[] = [
  log,
  {
    ...log,
    id: 'log-2',
    created_by_end_user: null,
    created_by_account: { id: accountId, name: 'Mia Chen', email: 'mia@example.test' },
  },
]

let downloadRequests: CapturedLogExportDownload[]

beforeEach(() => {
  clearLogExportSubmissionStorage(TEST_WORKSPACE_ID, 'workflow', appId)
  downloadRequests = captureLogExportDownloads()
})

const fake = setupFakeApi(() => {
  let task: WorkflowLogExportLatestTaskResponse | null = null
  return {
    console: {
      workspaces: { current: { logExports: logExportResultDismissHandlers } },
      apps: {
        byAppId: {
          workflowAppLogs: {
            get: () => ({
              data: logs,
              total: logs.length,
              page: 1,
              limit: 10,
              has_more: false,
            }),
            identityOptions: {
              get: ({ query }) => ({
                data:
                  query.keyword === '042'
                    ? [{ id: olderEndUserId, label: 'customer-042', source: 'end-user' }]
                    : [],
              }),
            },
          },
          logDeletions: {
            latest: { get: () => ({ task: null }) },
            byTaskId: { get: () => activeDeletion },
            preview: {
              post: ({ body }) => {
                const count =
                  body.filters.log_kind === 'workflow' && body.filters.status === 'failed' ? 0 : 7
                return {
                  target_name: 'Report Builder',
                  preview_id: count ? '560533d7-8af5-43f9-b8d5-3499df2d6322' : null,
                  log_count: count,
                  row_count: count,
                }
              },
            },
          },
          workflowLogExports: {
            preview: { get: ({ query }) => ({ row_count: query?.status === 'failed' ? 0 : 3 }) },
            post: ({ body: filters }) => {
              task = {
                task_id: taskId,
                status: 'pending',
                estimated_rows: filters.estimated_rows,
                identity_labels: filters.identity_labels ?? [],
                filters: {
                  created_at__after: filters.created_at__after ?? null,
                  created_at__before: filters.created_at__before ?? null,
                  end_user_ids: filters.end_user_ids ?? [],
                  account_ids: filters.account_ids ?? [],
                  status: filters.status ?? null,
                  keyword: null,
                },
              }
              return { task_id: taskId, status: 'pending', estimated_rows: task.estimated_rows }
            },
            latest: { get: () => ({ task }) },
            byTaskId: {
              get: ({ params }) => {
                if (params.task_id !== taskId)
                  throw new Error(`Unexpected task_id: ${params.task_id}`)
                if (!task) throw new Error('The export must be created before reading its status')
                task = { ...task, status: 'ready' }
                return { task_id: taskId, status: 'ready', estimated_rows: task.estimated_rows }
              },
              downloadUrl: {
                post: ({ params }) =>
                  mockLogExportDownloadUrlResponse('workflow', params.app_id, params.task_id),
              },
            },
          },
        },
      },
    },
  }
})

async function renderLogs(
  {
    role = 'admin',
    sandbox = false,
    timezone = 'UTC',
  }: {
    role?: 'owner' | 'admin' | 'editor'
    sandbox?: boolean
    timezone?: string
  } = {},
  { wrapper: UrlState } = createNuqsTestWrapper(),
) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { id: logExportAccountId, timezone },
    currentWorkspace: { id: TEST_WORKSPACE_ID, role },
    systemFeatures: { deployment_edition: 'CLOUD' },
    features: { billing: { subscription: { plan: sandbox ? 'sandbox' : 'professional' } } },
  })
  const screen = await render(
    <ConsoleProvider>
      <UrlState>
        <Logs
          appDetail={createAppDetailFixture({
            id: appId,
            mode: 'workflow',
            name: 'Report Builder',
          })}
        />
      </UrlState>
    </ConsoleProvider>,
  )
  return screen
}

it('copies Workflow list filters including custom time range into export and resets on clear', async () => {
  vi.useFakeTimers({ toFake: ['Date'], shouldAdvanceTime: true })
  vi.setSystemTime(new Date('2026-11-24T12:00:00Z'))
  onTestFinished(() => {
    vi.useRealTimers()
  })
  await page.viewport(1024, 800)

  const screen = await renderLogs()
  const { workflowAppLogs, workflowLogExports } = fake.console.apps.byAppId
  const latestListQuery = () => workflowAppLogs.get.mock.lastCall?.[0].query
  const latestPreviewQuery = () => workflowLogExports.preview.get.mock.lastCall?.[0].query

  await expect.element(screen.getByText('Mia Chen', { exact: true })).toBeVisible()
  await screen.getByRole('combobox', { name: 'appLog.filter.period.last7days' }).click()
  await page.getByRole('option', { name: 'appLog.filter.period.custom' }).click()
  await screen.getByRole('button', { name: /time\.picker\.startDate/ }).click()
  await page.getByRole('button', { name: /November 12th, 2026/ }).click()
  await screen.getByRole('button', { name: /time\.picker\.endDate/ }).click()
  await page.getByRole('button', { name: /November 23rd, 2026/ }).click()
  await expect.element(screen.getByText('Nov 12', { exact: true })).toBeVisible()
  await expect.element(screen.getByText('Nov 23', { exact: true })).toBeVisible()

  await screen
    .getByRole('combobox', { name: 'appLog.table.header.status appLog.status.all' })
    .click()
  await page.getByRole('option', { name: 'appLog.status.succeeded' }).click()

  const identityLabel = 'appLog.table.header.endUser'
  await screen.getByRole('combobox', { name: identityLabel }).click()
  await page.getByRole('option', { name: /^Mia Chen\b/ }).click()
  await page
    .getByRole('dialog', { name: identityLabel })
    .getByRole('searchbox', { name: 'common.operation.search' })
    .fill('042')
  await page.getByRole('option', { name: /^customer-042\b/ }).click()
  await userEvent.keyboard('{Escape}')
  await screen.getByRole('searchbox', { name: 'common.operation.search' }).fill('report')
  await expect.poll(() => latestListQuery()?.keyword).toBe('report')
  const listFilters = latestListQuery()
  expect(listFilters).toMatchObject({
    account_ids: [accountId],
    end_user_ids: [olderEndUserId],
    created_at__after: '2026-11-12T00:00:00Z',
    created_at__before: '2026-11-23T23:59:59.999999Z',
  })

  await screen.getByRole('button', { name: 'appLog.export.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const timeRange = dialog.getByRole('combobox', { name: 'appLog.filter.timeRange' })
  const status = dialog.getByRole('combobox', { name: 'appLog.table.header.status' })
  await expect.element(timeRange).toHaveTextContent('appLog.filter.period.custom')
  await expect
    .element(dialog.getByRole('tab', { name: 'common.operation.delete' }))
    .not.toBeInTheDocument()
  await expect.element(status).toHaveTextContent('appLog.status.succeeded')
  await expect
    .element(dialog.getByText('appLog.export.previewWorkflowDescription', { exact: true }))
    .toBeVisible()
  const defaultRange = {
    created_at__after: '2026-11-17T00:00:00Z',
    created_at__before: '2026-11-24T23:59:59.999999Z',
  }
  expect(latestPreviewQuery()).toMatchObject({
    created_at__after: '2026-11-12T00:00:00Z',
    created_at__before: '2026-11-23T23:59:59.999999Z',
    end_user_ids: [olderEndUserId],
    account_ids: [accountId],
    status: 'succeeded',
  })
  expect(latestPreviewQuery()).not.toHaveProperty('keyword')
  expect(latestPreviewQuery()).not.toHaveProperty('page')

  await dialog.getByRole('button', { name: /time\.picker\.to/ }).click()
  await page.getByRole('button', { name: /November 22nd, 2026/ }).click()
  await expect
    .poll(() => latestPreviewQuery()?.created_at__before)
    .toBe('2026-11-22T23:59:59.999999Z')

  await timeRange.click()
  await page.getByRole('option', { name: 'appLog.filter.period.last7days' }).click()
  await expect.element(timeRange).toHaveTextContent('appLog.filter.period.last7days')
  await expect.poll(latestPreviewQuery).toMatchObject(defaultRange)

  await status.click()
  await page.getByRole('option', { name: 'appLog.status.all' }).click()
  await expect.element(status).toHaveTextContent('appLog.status.all')
  await expect.poll(latestPreviewQuery).not.toHaveProperty('status')
  expect(latestPreviewQuery()).toMatchObject({
    end_user_ids: [olderEndUserId],
    account_ids: [accountId],
  })

  await dialog.getByRole('combobox', { name: identityLabel }).click()
  const picker = page.getByRole('dialog', { name: identityLabel })
  const pickerSearch = picker.getByRole('searchbox', { name: 'common.operation.search' })
  await pickerSearch.fill('customer-')
  await picker.getByRole('option', { name: /^customer-001\b/ }).click()
  await expect.poll(latestPreviewQuery).toMatchObject({
    end_user_ids: [olderEndUserId, endUserId],
    account_ids: [accountId],
  })

  await pickerSearch.fill('')
  const accountOption = picker.getByRole('option', { name: /^Mia Chen\b/ })
  await accountOption.click()
  await expect.element(picker).toBeVisible()
  await expect.element(accountOption).toHaveAttribute('aria-selected', 'false')
  await expect.poll(latestPreviewQuery).not.toHaveProperty('account_ids')
  expect(latestPreviewQuery()?.end_user_ids).toEqual([olderEndUserId, endUserId])
  expect(latestListQuery()).toEqual(listFilters)
  expect(workflowLogExports.post).not.toHaveBeenCalled()
})

it('deselects export identities and returns focus to the filter on Escape', async () => {
  const screen = await renderLogs()
  const { workflowLogExports } = fake.console.apps.byAppId
  const latestPreviewQuery = () => workflowLogExports.preview.get.mock.lastCall?.[0].query
  const identityLabel = 'appLog.table.header.endUser'
  await expect.element(screen.getByText('Mia Chen', { exact: true })).toBeVisible()

  await screen.getByRole('button', { name: 'appLog.export.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const identity = dialog.getByRole('combobox', { name: identityLabel })
  await identity.click()
  const picker = page.getByRole('dialog', { name: identityLabel })
  const endUserOption = picker.getByRole('option', { name: /^customer-001\b/ })
  const accountOption = picker.getByRole('option', { name: /^Mia Chen\b/ })
  await endUserOption.click()
  await accountOption.click()
  await expect.poll(latestPreviewQuery).toMatchObject({
    end_user_ids: [endUserId],
    account_ids: [accountId],
  })

  await endUserOption.click()
  await accountOption.click()
  await userEvent.keyboard('{Escape}')

  await expect.element(identity).toHaveFocus()
  await expect.element(identity).toHaveTextContent('appLog.filter.identitiesAll')
  await expect.poll(latestPreviewQuery).not.toHaveProperty('end_user_ids')
  expect(latestPreviewQuery()).not.toHaveProperty('account_ids')
})

it('disables export when preview has zero matches and submits the selected filters', async () => {
  const screen = await renderLogs()
  const { workflowLogExports } = fake.console.apps.byAppId
  await expect.element(screen.getByText('Mia Chen', { exact: true })).toBeVisible()

  await screen.getByRole('button', { name: 'appLog.export.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const status = dialog.getByRole('combobox', { name: 'appLog.table.header.status' })
  const submit = dialog.getByRole('button', { name: 'appLog.export.submit' })

  await status.click()
  await page.getByRole('option', { name: 'appLog.status.failed' }).click()
  const summary = dialog.getByRole('status')
  await expect.element(summary).toHaveTextContent('appLog.export.noMatches')
  await expect
    .element(dialog.getByText('appLog.export.noMatchesDescription', { exact: true }))
    .toBeVisible()
  await expect.element(dialog.getByRole('alert')).not.toBeInTheDocument()
  await expect.element(submit).toBeDisabled()

  await status.click()
  await page.getByRole('option', { name: 'appLog.status.succeeded' }).click()
  await expect.element(submit).toBeEnabled()
  await expect.element(summary).toHaveTextContent('appLog.export.previewRunCount:{"count":3}')
  await submit.click()

  await expect
    .poll(() => workflowLogExports.post.mock.calls.map(([{ body }]) => body))
    .toEqual([
      expect.objectContaining({
        status: 'succeeded',
        estimated_rows: 3,
      }),
    ])
  await expect
    .element(dialog.getByText('appLog.export.progressReady', { exact: true }))
    .toBeVisible()
  await expect
    .poll(() => downloadRequests)
    .toEqual([expectedLogExportDownload(mockLogExportDownloadHref('workflow', appId, taskId))])
})

it('restores the completed export summary and download link when reopened', async () => {
  const screen = await renderLogs()
  await expect.element(screen.getByText('Mia Chen', { exact: true })).toBeVisible()

  const trigger = screen.getByRole('button', { name: 'appLog.export.title' })
  await trigger.click()
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const identityField = dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' })
  await identityField.click()
  await page.getByRole('option', { name: /^Mia Chen\b/ }).click()
  await userEvent.keyboard('{Escape}')
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()

  await expect
    .element(dialog.getByText('appLog.export.progressReady', { exact: true }))
    .toBeVisible()
  await dialog.getByRole('button', { name: 'common.operation.close', exact: true }).last().click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()

  await trigger.click()
  const last = dialog.getByRole('group', { name: 'appLog.export.last' })
  const download = last.getByRole('button', { name: 'common.operation.download' })
  await expect.element(download).toBeVisible()
  await download.click()
  await expect
    .poll(() => downloadRequests.at(-1))
    .toEqual(expectedLogExportDownload(mockLogExportDownloadHref('workflow', appId, taskId)))
  await expect.element(last.getByText('Mia Chen', { exact: true })).toBeVisible()
})

// spec: app-log-deletion/resolve-unsupported-filters-before-preview
// spec: app-log-deletion/review-the-applicable-filters
it('ignores keywords and defaults running Workflow logs to all final statuses for deletion', async () => {
  await page.viewport(1024, 800)
  const screen = await renderLogs({ role: 'owner' })
  const { workflowAppLogs, workflowLogExports, logDeletions } = fake.console.apps.byAppId
  await screen
    .getByRole('combobox', { name: 'appLog.table.header.status appLog.status.all' })
    .click()
  await page.getByRole('option', { name: 'appLog.status.running' }).click()
  await screen.getByRole('searchbox', { name: 'common.operation.search' }).fill('report')
  await expect
    .poll(() => workflowAppLogs.get.mock.lastCall?.[0].query)
    .toMatchObject({
      keyword: 'report',
      status: 'running',
    })

  await screen.getByRole('button', { name: 'appLog.management.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.management.title' })
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  const status = dialog.getByRole('combobox', { name: 'appLog.table.header.status' })
  await expect.element(status).toHaveTextContent('appLog.deletion.allTerminal')
  await expect.element(dialog.getByRole('note')).not.toBeInTheDocument()
  await expect
    .element(dialog.getByRole('button', { name: 'appLog.deletion.deleteLogs' }))
    .toBeEnabled()
  expect(logDeletions.preview.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId },
    body: {
      filters: {
        log_kind: 'workflow',
        created_at__after: expect.stringMatching(/Z$/),
        created_at__before: expect.stringMatching(/Z$/),
        end_user_ids: [],
        account_ids: [],
        status: null,
      },
    },
  })

  await status.click()
  const options = page.getByRole('listbox').getByRole('option')
  await expect
    .element(page.getByRole('option', { name: 'appLog.deletion.allTerminal' }))
    .toBeVisible()
  for (const value of ['succeeded', 'failed', 'stopped', 'partial-succeeded']) {
    await expect
      .element(page.getByRole('option', { name: `appLog.status.${value}`, exact: true }))
      .toBeVisible()
  }
  expect(options.elements()).toHaveLength(5)
  await page.getByRole('option', { name: 'appLog.status.failed' }).click()
  await expect.element(status).toHaveTextContent('appLog.status.failed')

  await dialog.getByRole('tab', { name: 'common.operation.export' }).click()
  await expect.element(status).toHaveTextContent('appLog.status.running')
  await expect
    .poll(() => workflowLogExports.preview.get.mock.lastCall?.[0].query?.status)
    .toBe('running')
})

// spec: app-log-deletion/review-the-applicable-filters
// spec: app-log-deletion/preview-the-number-of-workflow-runs
it('previews the selected terminal runs in UTC and requires a nonempty result to continue', async () => {
  vi.useFakeTimers({ toFake: ['Date'], shouldAdvanceTime: true })
  vi.setSystemTime(new Date('2026-11-24T20:00:00Z'))
  onTestFinished(() => {
    vi.useRealTimers()
  })
  const screen = await renderLogs({ role: 'owner', timezone: 'Asia/Shanghai' })
  const { preview } = fake.console.apps.byAppId.logDeletions
  await screen
    .getByRole('combobox', { name: 'appLog.table.header.status appLog.status.all' })
    .click()
  await page.getByRole('option', { name: 'appLog.status.failed' }).click()
  await screen.getByRole('button', { name: 'appLog.management.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.management.title' })
  await dialog.getByRole('tab', { name: 'common.operation.delete' }).click()
  const status = dialog.getByRole('combobox', { name: 'appLog.table.header.status' })
  const deleteButton = dialog.getByRole('button', { name: 'appLog.deletion.deleteLogs' })
  await expect.element(status).toHaveTextContent('appLog.status.failed')
  await expect.element(dialog.getByText('appLog.deletion.noMatches')).toBeVisible()
  await expect.element(deleteButton).toBeDisabled()
  const filters = {
    log_kind: 'workflow',
    created_at__after: '2026-11-17T16:00:00.000Z',
    created_at__before: '2026-11-25T15:59:59.999999Z',
    end_user_ids: [],
    account_ids: [],
  }
  expect(preview.post).toHaveBeenCalledExactlyOnceWith({
    params: { app_id: appId },
    body: { filters: { ...filters, status: 'failed' } },
  })

  await status.click()
  await page.getByRole('option', { name: 'appLog.status.succeeded' }).click()
  const estimate = dialog.getByText('appLog.export.previewRunCount:{"count":7}', { exact: true })
  await expect.element(estimate).toBeVisible()
  await expect.element(estimate).not.toHaveTextContent('previewConversationCount')
  await expect.element(estimate).not.toHaveTextContent('previewMessageCount')
  await expect.element(deleteButton).toBeEnabled()
  expect(preview.post).toHaveBeenNthCalledWith(2, {
    params: { app_id: appId },
    body: { filters: { ...filters, status: 'succeeded' } },
  })
  await deleteButton.click()
  const confirmation = page.getByRole('alertdialog', { name: 'appLog.deletion.confirmTitle' })
  await expect.element(confirmation.getByText('appLog.status.succeeded')).toBeVisible()
  await expect.element(confirmation.getByText('appLog.deletion.workflowWarning')).toBeVisible()
})

// spec: app-log-deletion/manage-existing-work-after-a-downgrade
// spec: app-log-deletion/reopen-an-application-with-active-work
it('lets a downgraded Owner see and stop an existing Workflow deletion', async () => {
  const { logDeletions } = fake.console.apps.byAppId
  logDeletions.latest.get.mockResolvedValue({ task: activeDeletion })
  const screen = await renderLogs({ role: 'owner', sandbox: true })
  await screen.getByRole('button', { name: 'appLog.management.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.management.title' })
  const deleteTab = dialog.getByRole('tab', { name: 'common.operation.delete' })
  await deleteTab.click()
  await expect.element(dialog.getByRole('status')).toMatchTextContent('appLog.deletion.processing')
  await expect
    .element(dialog.getByRole('button', { name: 'appLog.deletion.history' }))
    .toBeVisible()
  await expect
    .element(dialog.getByRole('progressbar', { name: 'appLog.deletion.deleteLogs' }))
    .toBeVisible()
  await expect.element(dialog.getByText('appLog.status.succeeded')).toBeVisible()
  await expect.element(dialog.getByText(/previewRunCount.*3/)).toBeVisible()
  await expect.element(dialog.getByRole('button', { name: 'appLog.deletion.stop' })).toBeEnabled()
  await expect
    .element(dialog.getByRole('button', { name: 'appLog.deletion.deleteLogs' }))
    .not.toBeInTheDocument()
  expect(logDeletions.preview.post).not.toHaveBeenCalled()
})

it('lets Cloud Sandbox managers edit filters and open pricing without starting an export', async () => {
  const urlState = createNuqsTestWrapper()
  const screen = await renderLogs({ sandbox: true }, urlState)
  await expect
    .element(screen.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
    .toBeVisible()
  await screen.getByRole('button', { name: 'appLog.export.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  await expect.element(dialog.getByText('appLog.export.upgradeTitle')).toBeVisible()
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.filter.timeRange' }))
    .toBeEnabled()
  await expect
    .element(dialog.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
    .toBeEnabled()
  const status = dialog.getByRole('combobox', { name: 'appLog.table.header.status' })
  await status.click()
  await page.getByRole('option', { name: 'appLog.status.succeeded' }).click()
  await expect.element(status).toHaveTextContent('appLog.status.succeeded')
  await expect.element(dialog.getByRole('button', { name: 'appLog.export.submit' })).toBeDisabled()

  await dialog.getByRole('button', { name: 'billing.upgradeBtn.encourage' }).click()
  await expect
    .poll(() => urlState.onUrlUpdate.mock.lastCall?.[0].searchParams.get('pricing'))
    .toBe('open')

  const { workflowLogExports } = fake.console.apps.byAppId
  expect(workflowLogExports.latest.get).not.toHaveBeenCalled()
  expect(workflowLogExports.preview.get).not.toHaveBeenCalled()
  expect(workflowLogExports.post).not.toHaveBeenCalled()
})

it('keeps the Workflow Logs identity filter available to editors', async () => {
  const screen = await renderLogs({ role: 'editor' })
  await expect
    .element(screen.getByRole('combobox', { name: 'appLog.table.header.endUser' }))
    .toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'appLog.export.title' }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('button', { name: 'appLog.management.title' }))
    .not.toBeInTheDocument()
})
