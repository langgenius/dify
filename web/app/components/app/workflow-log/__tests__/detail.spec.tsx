import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import DetailPanel from '../detail'
import { createLogRun } from './run-fixture'

const navigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const { fetchRunDetail, fetchTracingList } = vi.hoisted(() => ({
  fetchRunDetail: vi.fn(),
  fetchTracingList: vi.fn(),
}))
vi.mock('@/service/log', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/log')>()),
  fetchRunDetail,
  fetchTracingList,
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.traceRuns.bySourceKind.bySourceId.get': () => ({ status: 'not_collected' }),
      'apps.byAppId.workflowAppLogs.byWorkflowRunId.agentCallNodeExecutions.get': () => ({
        data: [],
      }),
    }),
  }
})
beforeEach(() => {
  fetchRunDetail.mockImplementation(async (_owner: unknown, runId: string) => createLogRun(runId))
  fetchTracingList.mockImplementation(async (_owner: unknown, runId: string) => ({
    data: [createNodeTracing({ title: `Execution for ${runId}` })],
  }))
})

it('loads and displays the selected run and its execution trace', async () => {
  const user = userEvent.setup()
  render(
    <Sheet open>
      <SheetContent>
        <DetailPanel appId="app-456" runID="run-789" />
      </SheetContent>
    </Sheet>,
  )
  expect(fetchRunDetail).toHaveBeenCalledWith({ kind: 'app', appId: 'app-456' }, 'run-789')
  expect(
    screen.queryByRole('button', { name: 'appLog.runDetail.testWithParams' }),
  ).not.toBeInTheDocument()
  await user.click(screen.getByRole('tab', { name: 'runLog.tracing' }))
  expect(await screen.findByText('Execution for run-789')).toBeInTheDocument()
  expect(fetchTracingList).toHaveBeenCalledWith({ kind: 'app', appId: 'app-456' }, 'run-789')
})

it('requests no run data without a selected run', () => {
  render(
    <Sheet open>
      <SheetContent>
        <DetailPanel appId="app-456" runID="" />
      </SheetContent>
    </Sheet>,
  )
  expect(
    screen.getByRole('heading', { name: 'appLog.runDetail.workflowTitle' }),
  ).toBeInTheDocument()
  expect(fetchRunDetail).not.toHaveBeenCalled()
  expect(fetchTracingList).not.toHaveBeenCalled()
})

it('requests dismissal from the close action', async () => {
  const user = userEvent.setup()
  const onOpenChange = vi.fn()
  render(
    <Sheet open onOpenChange={onOpenChange}>
      <SheetContent>
        <DetailPanel appId="test-app-id" runID="run-123" />
      </SheetContent>
    </Sheet>,
  )
  await user.click(screen.getByRole('button', { name: 'common.operation.close' }))
  expect(onOpenChange).toHaveBeenCalledOnce()
  expect(onOpenChange).toHaveBeenCalledWith(
    false,
    expect.objectContaining({ reason: 'close-press' }),
  )
})

it('navigates to replay the selected run', async () => {
  const user = userEvent.setup()
  render(
    <Sheet open>
      <SheetContent>
        <DetailPanel appId="app-replay-test" runID="run-to-replay" canReplay />
      </SheetContent>
    </Sheet>,
  )
  await user.click(screen.getByRole('button', { name: 'appLog.runDetail.testWithParams' }))
  expect(navigation.router.push).toHaveBeenCalledWith(
    '/app/app-replay-test/workflow?replayRunId=run-to-replay',
  )
})
