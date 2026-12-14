import type { WorkflowAppLogPaginationResponse } from '@dify/contracts/api/console/apps/types.gen'
import { render } from 'vitest-browser-react'
import { WorkflowRunTriggeredFrom } from '@/models/log'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import WorkflowAppLogList from '../list'

it('keeps long plugin event names within a regular log row and shows the full name on hover', async () => {
  const { wrapper: Providers } = createConsoleQueryWrapper()
  const eventName =
    'Customer feedback submitted for a recently resolved support ticket in the external help desk'
  const logs = {
    page: 1,
    limit: 10,
    total: 2,
    has_more: false,
    data: [eventName, 'Issue created'].map((name, index) => ({
      id: `log-${index}`,
      workflow_run: { id: `run-${index}`, triggered_from: WorkflowRunTriggeredFrom.PLUGIN },
      details: { trigger_metadata: { event_name: name } },
    })),
  }
  const screen = await render(
    <Providers>
      <WorkflowAppLogList
        logs={logs}
        appDetail={createAppDetailFixture({ mode: 'workflow' })}
        onRefresh={vi.fn()}
      />
    </Providers>,
  )

  const longEvent = screen.getByRole('cell', { name: eventName })
  const shortEvent = screen.getByRole('cell', { name: 'Issue created' })
  await expect.element(longEvent).toBeVisible()
  await expect.element(shortEvent).toBeVisible()
  expect(longEvent.element().getBoundingClientRect().height).toBe(
    shortEvent.element().getBoundingClientRect().height,
  )
  const fullName = screen.getByText(eventName).nth(1)
  await expect.element(fullName).not.toBeInTheDocument()
  await longEvent.getByText(eventName).hover()
  await expect.element(fullName).toBeVisible()
})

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
  expect(initialPositions).toHaveLength(6)

  const page = { page: 1, limit: 10, has_more: false }
  const data = Array.from({ length: 11 }, (_, index) => ({
    id: `log-${index}`,
    created_by_end_user: {
      id: 'user-1',
      type: 'service_api' as const,
      is_anonymous: false,
      session_id: sessionId,
    },
  }))
  await screen.rerender(
    list({ ...page, total: data.length, data: data.slice(0, 10), has_more: true }),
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

  await screen.rerender(list({ ...page, limit: 25, total: data.length, data }))
  expect(viewport.scrollTop).toBe(0)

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
