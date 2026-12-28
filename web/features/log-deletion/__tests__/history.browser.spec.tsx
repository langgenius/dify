import type { LogExportIdentityLabel } from '@dify/contracts/api/console/apps/types.gen'
import type { DeletionTarget } from '../use-log-deletion'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { consoleQuery } from '@/service/console'
import { TEST_AGENT_ID, TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, hold, networkError, setupFakeApi } from '@/test/fake-api'
import { LogDeletionHistory } from '../history'
import { deletionTask } from './fixtures'

const endUserId = 'e0c627f9-78d3-4dce-86a0-a19e245f465b'
const failed = {
  ...deletionTask({
    log_kind: 'conversation',
    start: '2026-11-17T00:00:00Z',
    end: '2026-11-24T23:59:59Z',
    end_user_ids: [endUserId],
    account_ids: [],
    annotation_status: 'not_annotated',
  }),
  status: 'failed' as const,
  created_at: '2026-12-22T01:03:00Z',
  cutoff_at: '2026-11-24T23:59:59Z',
  estimated_count: 20,
  deleted_log_count: 10,
  deleted_row_count: 38,
  skipped_count: 2,
  error_message: 'The deletion timed out.',
}
const empty = { page: 1, limit: 10, items: [], total: 0, has_more: false }
const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        logDeletions: { get: () => ({ ...empty, items: [failed], total: 1 }) },
      },
    },
    agent: { byAgentId: { logDeletions: { get: () => empty } } },
  },
})

async function openHistory(params: DeletionTarget, identities?: LogExportIdentityLabel[]) {
  const { wrapper: Providers, queryClient } = createConsoleQueryWrapper()
  const screen = await render(
    <Providers>
      <LogDeletionHistory params={params} identities={identities} timezone="Asia/Shanghai" />
    </Providers>,
  )
  const name = 'appLog.deletion.history'
  await screen.getByRole('button', { name }).click()
  return { dialog: page.getByRole('dialog', { name }), queryClient }
}

// spec: app-log-deletion/inspect-a-partial-failure
it('shows committed counts and the original selection when inspecting a partially failed deletion', async () => {
  const params = { app_id: TEST_APP_ID }
  const { dialog } = await openHistory(params)
  const record = dialog.getByRole('listitem')
  await expect.element(record.getByText('appLog.deletion.failed')).toBeVisible()
  await expect
    .element(dialog.getByText(/Asia\/Shanghai|common\.language\.timezone/))
    .not.toBeInTheDocument()
  await expect.element(record.getByRole('button')).not.toBeInTheDocument()
  await expect.element(record.getByText(failed.requested_by)).not.toBeInTheDocument()
  await expect
    .element(record.getByText(/previewConversationCount.*10.*previewMessageCount.*38.*skipped.*2/))
    .toBeVisible()
  expect(fake.console.apps.byAppId.logDeletions.get).toHaveBeenCalledExactlyOnceWith({
    params,
    query: { page: 1, limit: 10 },
  })
  await expect.element(record.getByText(/Dec 22, 2026, 9:03 AM/)).toBeVisible()
  for (const text of [
    /lastRange.*Nov 17.*Nov 25/,
    `${endUserId} · appLog.filter.identityEndUser`,
    'appLog.filter.annotation.not_annotated',
    failed.error_message,
  ]) {
    await expect.element(record.getByText(text)).toBeVisible()
  }
})

it('distinguishes an unavailable Agent history from an empty one after retry', async () => {
  const history = fake.console.agent.byAgentId.logDeletions.get
  history.mockRejectedValueOnce(networkError())
  const { dialog } = await openHistory({ agent_id: TEST_AGENT_ID })
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('requestErrors.generic.network')
  await dialog.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(dialog.getByRole('status')).toHaveTextContent('appLog.deletion.noHistory')
})

it('keeps the last page during a refresh failure and hides its scope when access is lost', async () => {
  const history = fake.console.apps.byAppId.logDeletions.get
  const params = { app_id: TEST_APP_ID }
  const { dialog, queryClient } = await openHistory(params, [
    { id: endUserId, source: 'end-user', label: 'customer-001' },
  ])
  const record = dialog.getByRole('listitem')
  await expect
    .element(record.getByText('customer-001 · appLog.filter.identityEndUser'))
    .toBeVisible()
  history.mockRejectedValueOnce(networkError())
  await queryClient.invalidateQueries({
    queryKey: consoleQuery.apps.byAppId.logDeletions.get.key({ input: { params } }),
  })
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('requestErrors.generic.network')
  await expect.element(record).toBeVisible()
  const retry = dialog.getByRole('button', { name: 'common.operation.retry' })
  const refresh = hold(history)
  await retry.click()
  await refresh.arrived
  await expect.element(retry).toBeDisabled()
  await expect.element(record).toBeVisible()
  refresh.reject(apiError({ status: 403, code: 'forbidden', message: 'Access revoked' }))
  await expect.element(record).not.toBeInTheDocument()
  await expect.element(dialog.getByRole('alert')).toHaveTextContent('Access revoked')
})

it('keeps the first page visible until the next page arrives without exposing raw error codes', async () => {
  const history = fake.console.apps.byAppId.logDeletions.get
  const items = Array.from({ length: 10 }, (_, i) => ({
    ...failed,
    task_id: failed.task_id.slice(0, -1) + i,
  }))
  history.mockResolvedValueOnce({ ...empty, items, total: 11, has_more: true })
  const { dialog } = await openHistory({ app_id: TEST_APP_ID })
  const next = dialog.getByRole('button', { name: 'common.pagination.next' })
  const secondPage = hold(history)
  await next.click()
  await secondPage.arrived
  await expect.element(dialog.getByRole('navigation')).toHaveAttribute('aria-busy', 'true')
  await expect.element(dialog.getByText(failed.error_message).first()).toBeVisible()
  expect(history).toHaveBeenLastCalledWith({
    params: { app_id: TEST_APP_ID },
    query: { page: 2, limit: 10 },
  })
  secondPage.resolve({
    ...empty,
    page: 2,
    total: 11,
    items: [{ ...failed, error_message: null, error_code: 'max_attempts_exceeded' }],
  })
  await expect.element(dialog.getByText(failed.error_message)).not.toBeInTheDocument()
  await expect.element(dialog.getByText('appLog.deletion.failed')).toBeVisible()
  await expect.element(dialog.getByText('max_attempts_exceeded')).not.toBeInTheDocument()
})
