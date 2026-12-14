import type { WorkflowAppLogPaginationResponse } from '@dify/contracts/api/console/apps/types.gen'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import WorkflowAppLogList from '../list'

it('keeps workflow columns in place and the empty message in view when results change', async () => {
  const { wrapper: Providers } = createConsoleQueryWrapper()
  const appDetail = createAppDetailFixture({ mode: 'workflow' })
  const sessionId = 'customer-session-with-a-long-identifier'
  const list = (logs?: WorkflowAppLogPaginationResponse) => (
    <Providers>
      <div role="region" aria-label="Logs" style={{ width: 400 }}>
        <WorkflowAppLogList logs={logs} appDetail={appDetail} onRefresh={vi.fn()} />
      </div>
    </Providers>
  )
  const screen = await render(list())
  const headerPositions = () =>
    screen
      .getByRole('columnheader')
      .all()
      .map((header) => header.element().getBoundingClientRect().left)
  const initialPositions = headerPositions()

  const page = { page: 1, limit: 10, has_more: false }
  await screen.rerender(
    list({
      ...page,
      total: 1,
      data: [
        {
          id: 'log-1',
          created_by_end_user: {
            id: 'user-1',
            type: 'service_api',
            is_anonymous: false,
            session_id: sessionId,
          },
        },
      ],
    }),
  )
  await expect.element(screen.getByText(sessionId)).toBeVisible()
  expect(headerPositions()).toEqual(initialPositions)

  await screen.rerender(list({ ...page, total: 0, data: [] }))
  const message = screen.getByText('appLog.table.empty.element.title')
  await expect.element(message).toBeVisible()
  expect(headerPositions()).toEqual(initialPositions)
  const bounds = screen.getByRole('region', { name: 'Logs' }).element().getBoundingClientRect()
  const title = message.element().getBoundingClientRect()
  expect(title.left).toBeGreaterThanOrEqual(bounds.left)
  expect(title.right).toBeLessThanOrEqual(bounds.right)
})
