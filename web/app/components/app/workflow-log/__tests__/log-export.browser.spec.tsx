import type {
  WorkflowAppLogPartialResponse,
  WorkflowLogExportLatestTaskResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { CapturedLogExportDownload } from '@/features/log-export/__tests__/test-helpers'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  captureLogExportDownloads,
  clearLogExportSubmissionStorage,
  expectedAutoLogExportDownload,
  logExportAccountId,
  logExportResultDismissHandlers,
} from '@/features/log-export/__tests__/test-helpers'
import { MAX_LOG_IDENTITIES_PER_SOURCE } from '@/features/logs/filters/log-identity'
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
  }: {
    role?: 'admin' | 'editor'
    sandbox?: boolean
  } = {},
  { wrapper: UrlState } = createNuqsTestWrapper(),
) {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { id: logExportAccountId, timezone: 'UTC' },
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
    .getByRole('combobox', { name: 'common.operation.search' })
    .fill('042')
  await page.getByRole('option', { name: /^customer-042\b/ }).click()
  await page.getByText('appLog.workflowTitle', { exact: true }).click()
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
  const timeRange = dialog.getByRole('combobox', { name: 'appLog.export.timeRange' })
  const status = dialog.getByRole('combobox', { name: 'appLog.table.header.status' })
  await expect.element(timeRange).toHaveTextContent('appLog.filter.period.custom')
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

  await dialog
    .getByRole('button', { name: 'appLog.export.clearFilter:{"label":"appLog.export.timeRange"}' })
    .click()
  await expect.element(timeRange).toHaveTextContent('appLog.filter.period.last7days')
  await expect.poll(latestPreviewQuery).toMatchObject(defaultRange)

  await dialog
    .getByRole('button', {
      name: 'appLog.export.clearFilter:{"label":"appLog.table.header.status"}',
    })
    .click()
  await expect.element(status).toHaveTextContent('appLog.status.all')
  await expect.poll(latestPreviewQuery).not.toHaveProperty('status')
  expect(latestPreviewQuery()).toMatchObject({
    end_user_ids: [olderEndUserId],
    account_ids: [accountId],
  })

  await dialog.getByRole('combobox', { name: identityLabel }).click()
  const picker = page.getByRole('dialog', { name: identityLabel })
  await picker.getByRole('combobox', { name: 'common.operation.search' }).fill('customer-')
  const selectAll = picker.getByRole('checkbox', { name: 'common.operation.selectAll' })
  await expect.element(selectAll).toBePartiallyChecked()
  await selectAll.click()
  await expect.element(selectAll).toBeChecked()
  await expect.poll(latestPreviewQuery).toMatchObject({
    end_user_ids: [olderEndUserId, endUserId],
    account_ids: [accountId],
  })

  const removeAccount = picker.getByRole('button', {
    name: 'appLog.export.removeIdentity:{"name":"Mia Chen"}',
  })
  await removeAccount.click()
  await expect.element(picker).toBeVisible()
  await expect.element(removeAccount).not.toBeInTheDocument()
  await expect.poll(latestPreviewQuery).not.toHaveProperty('account_ids')
  expect(latestPreviewQuery()?.end_user_ids).toEqual([olderEndUserId, endUserId])
  expect(latestListQuery()).toEqual(listFilters)
  expect(workflowLogExports.post).not.toHaveBeenCalled()
})

it('clears export identities by keyboard and returns focus to the filter', async () => {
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
  await picker.getByRole('checkbox', { name: 'common.operation.selectAll' }).click()
  await expect.poll(latestPreviewQuery).toMatchObject({
    end_user_ids: [endUserId],
    account_ids: [accountId],
  })

  await userEvent.keyboard('{Escape}')
  await expect.element(identity).toHaveFocus()
  const clear = dialog.getByRole('button', {
    name: `appLog.export.clearFilter:${JSON.stringify({ label: identityLabel })}`,
  })
  await userEvent.keyboard('{Tab}')
  await expect.element(clear).toHaveFocus()
  await userEvent.keyboard('{Enter}')

  await expect.element(identity).toHaveFocus()
  await expect.element(identity).toHaveTextContent('appLog.export.identitiesAll')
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
    .toEqual([
      expectedAutoLogExportDownload(
        `/log-exports/${TEST_WORKSPACE_ID}/workflow/${appId}/${taskId}`,
      ),
    ])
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
  await dialog.getByRole('heading', { name: 'appLog.export.title' }).click()
  await dialog.getByRole('button', { name: 'appLog.export.submit' }).click()

  await expect
    .element(dialog.getByText('appLog.export.progressReady', { exact: true }))
    .toBeVisible()
  await dialog.getByRole('button', { name: 'common.operation.close', exact: true }).last().click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.element(trigger).toHaveFocus()

  await trigger.click()
  const last = dialog.getByRole('group', { name: 'appLog.export.last' })
  const download = last.getByRole('link', { name: 'common.operation.download' })
  await expect.element(download).toBeVisible()
  await expect
    .element(download)
    .toHaveAttribute('href', `/log-exports/${TEST_WORKSPACE_ID}/workflow/${appId}/${taskId}`)
  await expect.element(last.getByText('Mia Chen', { exact: true })).toBeVisible()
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
    .element(dialog.getByRole('combobox', { name: 'appLog.export.timeRange' }))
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
})

it('keeps select all clickable to clear visible identities after hitting the per-source cap', async () => {
  const screen = await renderLogs()
  const { workflowAppLogs, workflowLogExports } = fake.console.apps.byAppId
  const latestPreviewQuery = () => workflowLogExports.preview.get.mock.lastCall?.[0].query
  const bulkEndUsers = Array.from({ length: MAX_LOG_IDENTITIES_PER_SOURCE + 5 }, (_, index) => ({
    id: `00000000-0000-4000-8000-${String(index + 1).padStart(12, '0')}`,
    label: `bulk-${String(index + 1).padStart(3, '0')}`,
    source: 'end-user' as const,
  }))
  workflowAppLogs.identityOptions.get.mockResolvedValue({ data: bulkEndUsers })

  await expect.element(screen.getByText('Mia Chen', { exact: true })).toBeVisible()
  await screen.getByRole('button', { name: 'appLog.export.title' }).click()
  const dialog = page.getByRole('dialog', { name: 'appLog.export.title' })
  const identityLabel = 'appLog.table.header.endUser'
  await dialog.getByRole('combobox', { name: identityLabel }).click()

  const picker = page.getByRole('dialog', { name: identityLabel })
  await picker.getByRole('combobox', { name: 'common.operation.search' }).fill('bulk-')
  await expect
    .element(
      picker.getByRole('option', {
        name: new RegExp(`bulk-${String(MAX_LOG_IDENTITIES_PER_SOURCE + 5).padStart(3, '0')}`),
      }),
    )
    .toBeVisible()

  const selectAll = picker.getByRole('checkbox', { name: 'common.operation.selectAll' })
  await selectAll.click()
  await expect
    .poll(() => latestPreviewQuery()?.end_user_ids?.length)
    .toBe(MAX_LOG_IDENTITIES_PER_SOURCE)
  await expect.element(selectAll).toBePartiallyChecked()
  await expect.element(selectAll).toBeEnabled()

  await selectAll.click()
  await expect.poll(() => latestPreviewQuery()?.end_user_ids).toBeUndefined()
  await expect.element(selectAll).not.toBeChecked()
  await expect.element(selectAll).not.toBePartiallyChecked()
})
