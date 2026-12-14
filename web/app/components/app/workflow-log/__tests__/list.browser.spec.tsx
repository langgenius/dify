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
      <div className="flex flex-col" style={{ width: 400, height: 180 }}>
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
  const viewport = screen.getByRole('region', { name: 'appLog.workflowTitle' }).element()
  const initialPositions = headerPositions()
  expect(initialPositions).toHaveLength(7)

  const page = { page: 1, limit: 10, has_more: false }
  await screen.rerender(
    list({
      ...page,
      total: 10,
      data: Array.from({ length: 10 }, (_, index) => ({
        id: `log-${index}`,
        created_by_end_user: {
          id: 'user-1',
          type: 'service_api' as const,
          is_anonymous: false,
          session_id: sessionId,
        },
      })),
    }),
  )
  await expect.element(screen.getByText(sessionId).first()).toBeVisible()
  expect(headerPositions()).toEqual(initialPositions)

  const header = screen
    .getByRole('columnheader', { name: 'appLog.table.header.startTime' })
    .element()
  const headerTop = header.getBoundingClientRect().top
  viewport.scrollTop = 80
  expect(viewport.scrollTop).toBeGreaterThan(0)
  expect(header.getBoundingClientRect().top).toBeCloseTo(headerTop)

  await screen.rerender(list({ ...page, total: 0, data: [] }))
  const message = screen.getByText('appLog.table.empty.element.title')
  await expect.element(message).toBeVisible()
  expect(headerPositions()).toEqual(initialPositions)
  viewport.scrollLeft = 200
  expect(viewport.scrollLeft).toBeGreaterThan(0)
  const bounds = viewport.getBoundingClientRect()
  const title = message.element().getBoundingClientRect()
  expect(title.left).toBeGreaterThanOrEqual(bounds.left)
  expect(title.right).toBeLessThanOrEqual(bounds.right)
})
