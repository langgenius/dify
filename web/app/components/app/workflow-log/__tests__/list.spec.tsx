import type {
  AppDetailWithSite,
  AppMode,
  WorkflowAppLogPaginationResponse,
  WorkflowAppLogPartialResponse,
  WorkflowRunForLogResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createNodeTracing } from '@/app/components/workflow/__tests__/fixtures'
import { APP_PAGE_LIMIT } from '@/config'
import { WorkflowRunTriggeredFrom } from '@/models/log'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/query-data'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import WorkflowAppLogList from '../list'
import { createLogRun } from './run-fixture'

const navigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

vi.mock('@/hooks/use-timestamp', () => ({
  default: () => ({
    formatTime: (timestamp: number, _format: string) => `formatted-${timestamp}`,
  }),
}))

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

vi.mock('@/app/components/workflow/block-icon', () => ({
  default: () => <div data-testid="block-icon">BlockIcon</div>,
}))

const createMockApp = (overrides: Partial<AppDetailWithSite> = {}): AppDetailWithSite =>
  createAppDetailFixture({
    id: 'test-app-id',
    name: 'Test App',
    mode: 'workflow',
    site: createAppSiteFixture({ access_token: 'token', app_base_url: 'https://example.com' }),
    ...overrides,
  })

const createMockWorkflowRun = (
  overrides: Partial<WorkflowRunForLogResponse> = {},
): WorkflowRunForLogResponse => ({
  id: 'run-1',
  version: '1.0.0',
  status: 'succeeded',
  elapsed_time: 1.234,
  total_tokens: 100,
  total_steps: 5,
  finished_at: Date.now(),
  triggered_from: WorkflowRunTriggeredFrom.APP_RUN,
  ...overrides,
})

const createMockWorkflowLog = (
  overrides: Partial<WorkflowAppLogPartialResponse> = {},
): WorkflowAppLogPartialResponse => ({
  id: 'log-1',
  workflow_run: createMockWorkflowRun(),
  created_from: 'web-app',
  created_by_role: 'account',
  created_by_account: {
    id: 'account-1',
    name: 'Test User',
    email: 'test@example.com',
  },
  created_at: Date.now(),
  ...overrides,
})

const createMockLogsResponse = (
  data: WorkflowAppLogPartialResponse[] = [],
  total = data.length,
): WorkflowAppLogPaginationResponse => ({
  data,
  has_more: data.length < total,
  limit: APP_PAGE_LIMIT,
  total,
  page: 1,
})

describe('WorkflowAppLogList', () => {
  const defaultOnRefresh = vi.fn()

  describe('Rendering', () => {
    it('fills every workflow column of the loading rows', () => {
      render(
        <WorkflowAppLogList
          logs={undefined}
          appDetail={createMockApp()}
          onRefresh={defaultOnRefresh}
        />,
      )

      const loadingRows = within(screen.getByRole('rowgroup', { busy: true })).getAllByRole('row', {
        hidden: true,
      })
      expect(loadingRows).toHaveLength(APP_PAGE_LIMIT)
      expect(within(loadingRows[0]!).getAllByRole('cell', { hidden: true })).toHaveLength(6)
    })

    it('should render loading state when appDetail is undefined', () => {
      const logs = createMockLogsResponse([createMockWorkflowLog()])

      const { container } = render(
        <WorkflowAppLogList logs={logs} appDetail={undefined} onRefresh={defaultOnRefresh} />,
      )

      expect(within(container).getByRole('progressbar')).toBeInTheDocument()
    })

    it('keeps the server page order and displays a static start time header', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({ id: 'log-1', created_at: 1000 }),
        createMockWorkflowLog({ id: 'log-2', created_at: 2000 }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      const header = screen.getByRole('columnheader', { name: 'appLog.table.header.startTime' })
      expect(within(header).queryByRole('button')).not.toBeInTheDocument()
      const [headerRow, firstRow] = screen.getAllByRole('row')
      const exposedHeader = within(headerRow!)
      expect(exposedHeader.queryByRole('cell')).not.toBeInTheDocument()
      expect(exposedHeader.getAllByRole('columnheader')).toHaveLength(
        within(firstRow!).getAllByRole('cell').length,
      )
      const timestamps = screen.getAllByRole('button', { name: /^formatted-/ })
      expect(timestamps.map((button) => button.textContent)).toEqual([
        'formatted-1000',
        'formatted-2000',
      ])
    })

    it('shows the workflow trigger without labelling runs as unread', () => {
      const logs = createMockLogsResponse([createMockWorkflowLog()])
      const workflowApp = createMockApp({ mode: 'workflow' as AppMode })

      render(
        <WorkflowAppLogList logs={logs} appDetail={workflowApp} onRefresh={defaultOnRefresh} />,
      )

      expect(screen.getByText('appLog.table.header.triggered_from')).toBeInTheDocument()
      expect(screen.queryAllByText('appLog.table.unread')).toHaveLength(0)
    })

    it('should not render trigger column for non-workflow apps', () => {
      const logs = createMockLogsResponse([createMockWorkflowLog()])
      const chatApp = createMockApp({ mode: 'advanced-chat' as AppMode })

      render(<WorkflowAppLogList logs={logs} appDetail={chatApp} onRefresh={defaultOnRefresh} />)

      expect(screen.queryByText('appLog.table.header.triggered_from')).not.toBeInTheDocument()
    })
  })

  it.each([
    'succeeded',
    'failed',
    'stopped',
    'running',
    'paused',
    'scheduled',
    'partial-succeeded',
  ])('displays the server run status %s', (status) => {
    render(
      <WorkflowAppLogList
        logs={createMockLogsResponse([
          createMockWorkflowLog({ workflow_run: createMockWorkflowRun({ status }) }),
        ])}
        appDetail={createMockApp()}
        onRefresh={defaultOnRefresh}
      />,
    )
    expect(screen.getByRole('cell', { name: `appLog.status.${status}` })).toBeVisible()
  })

  describe('User Info Display', () => {
    it('should display account name when created by account', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          created_by_account: { id: 'acc-1', name: 'John Doe', email: 'john@example.com' },
          created_by_end_user: undefined,
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      expect(screen.getByText('John Doe')).toBeInTheDocument()
    })

    it('should display end user session id when created by end user', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          created_by_end_user: {
            id: 'user-1',
            type: 'browser',
            is_anonymous: false,
            session_id: 'session-abc-123',
          },
          created_by_account: undefined,
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      expect(screen.getByText('session-abc-123')).toBeInTheDocument()
    })

    it('falls back to the creator ID when the session ID or account name is empty', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          id: 'user-log',
          created_by_role: 'end_user',
          created_by_end_user: {
            id: 'user-1',
            type: 'browser',
            is_anonymous: false,
            session_id: null,
          },
          created_by_account: null,
        }),
        createMockWorkflowLog({
          id: 'account-log',
          created_by_account: { id: 'acc-1', name: '', email: 'test@example.com' },
        }),
      ])
      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      expect(screen.getByRole('cell', { name: 'user-1' })).toBeVisible()
      expect(screen.getByRole('cell', { name: 'acc-1' })).toBeVisible()
    })

    it('uses the shared identity header and placeholder when no user is available', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          created_by_account: undefined,
          created_by_end_user: undefined,
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      expect(
        screen.getByRole('columnheader', { name: 'appLog.table.header.endUser' }),
      ).toBeVisible()
      expect(screen.getByRole('cell', { name: 'N/A' })).toBeVisible()
    })
  })

  describe('Sheet', () => {
    it.each(['keyboard', 'row'])(
      'restores focus to the selected log after %s opening and refresh',
      async (opening) => {
        const user = userEvent.setup()
        const appDetail = createMockApp()
        const onRefresh = vi.fn()

        const logs = createMockLogsResponse([
          createMockWorkflowLog({ id: 'log-1', created_at: 100 }),
          createMockWorkflowLog({ id: 'log-2', created_at: 200 }),
        ])
        const { rerender } = render(
          <WorkflowAppLogList logs={logs} appDetail={appDetail} onRefresh={onRefresh} />,
        )
        const trigger = screen.getByRole('button', { name: 'formatted-100' })
        if (opening === 'keyboard') {
          trigger.focus()
          await user.keyboard('{Enter}')
        } else {
          await user.click(screen.getByRole('row', { name: /formatted-100/ }))
        }
        const dialog = await screen.findByRole('dialog', { name: 'appLog.runDetail.workflowTitle' })
        await user.click(within(dialog).getByRole('tab', { name: 'runLog.tracing' }))
        expect(await within(dialog).findByText('Execution for run-1')).toBeInTheDocument()
        expect(fetchRunDetail).toHaveBeenCalledWith({ kind: 'app', appId: 'test-app-id' }, 'run-1')
        rerender(
          <WorkflowAppLogList
            logs={createMockLogsResponse([
              createMockWorkflowLog({ id: 'log-3', created_at: 300 }),
              ...logs.data,
            ])}
            appDetail={appDetail}
            onRefresh={onRefresh}
          />,
        )
        await user.keyboard('{Escape}')
        await waitFor(() => {
          expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
          expect(trigger).toHaveFocus()
        })
        expect(onRefresh).toHaveBeenCalledTimes(1)
      },
    )

    it('focuses the header close button on open and refreshes on close', async () => {
      const user = userEvent.setup()
      const onRefresh = vi.fn()
      const logs = createMockLogsResponse([createMockWorkflowLog({ id: 'log-1', created_at: 100 })])

      render(<WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={onRefresh} />)

      const trigger = screen.getByRole('button', { name: 'formatted-100' })
      await user.click(screen.getByRole('row', { name: /formatted-100/ }))
      const dialog = await screen.findByRole('dialog', { name: 'appLog.runDetail.workflowTitle' })
      expect(
        within(dialog).getByRole('button', { name: 'appLog.runDetail.testWithParams' }),
      ).toBeInTheDocument()
      const closeButton = within(dialog).getByRole('button', { name: 'common.operation.close' })
      await waitFor(() => {
        expect(closeButton).toHaveFocus()
      })

      await user.click(closeButton)
      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
        expect(trigger).toHaveFocus()
      })
      expect(onRefresh).toHaveBeenCalledTimes(1)
    })
  })

  describe('Replay Functionality', () => {
    it('should allow replay when triggered from app-run', async () => {
      const user = userEvent.setup()

      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          workflow_run: createMockWorkflowRun({
            id: 'run-to-replay',
            triggered_from: WorkflowRunTriggeredFrom.APP_RUN,
          }),
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      const dataRows = screen.getAllByRole('row')
      await user.click(dataRows[1]!)
      await screen.findByRole('dialog')

      const replayButton = screen.getByRole('button', { name: 'appLog.runDetail.testWithParams' })
      await user.click(replayButton)

      expect(navigation.router.push).toHaveBeenCalledWith(
        '/app/test-app-id/workflow?replayRunId=run-to-replay',
      )
    })

    it('should allow replay when triggered from debugging', async () => {
      const user = userEvent.setup()

      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          workflow_run: createMockWorkflowRun({
            id: 'debug-run',
            triggered_from: WorkflowRunTriggeredFrom.DEBUGGING,
          }),
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      const dataRows = screen.getAllByRole('row')
      await user.click(dataRows[1]!)
      await screen.findByRole('dialog')

      const replayButton = screen.getByRole('button', { name: 'appLog.runDetail.testWithParams' })
      await user.click(replayButton)
      expect(navigation.router.push).toHaveBeenCalledWith(
        '/app/test-app-id/workflow?replayRunId=debug-run',
      )
    })

    it('should not show replay for webhook triggers', async () => {
      const user = userEvent.setup()

      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          workflow_run: createMockWorkflowRun({
            id: 'webhook-run',
            triggered_from: WorkflowRunTriggeredFrom.WEBHOOK,
          }),
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      const dataRows = screen.getAllByRole('row')
      await user.click(dataRows[1]!)
      await screen.findByRole('dialog')

      expect(
        screen.queryByRole('button', { name: 'appLog.runDetail.testWithParams' }),
      ).not.toBeInTheDocument()
    })
  })

  describe('Runtime Display', () => {
    it('should display elapsed time with 3 decimal places', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          workflow_run: createMockWorkflowRun({ elapsed_time: 1.23456 }),
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      expect(screen.getByText('1.235s')).toBeInTheDocument()
    })

    it('distinguishes missing run data from zero duration and token count', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          id: 'zero',
          created_at: 100,
          workflow_run: createMockWorkflowRun({ elapsed_time: 0, total_tokens: 0 }),
        }),
        createMockWorkflowLog({ id: 'missing', created_at: 200, workflow_run: null }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      const zero = within(screen.getByRole('row', { name: /formatted-100/ }))
      expect(zero.getByRole('cell', { name: '0.000s' })).toBeVisible()
      expect(zero.getByRole('cell', { name: '0' })).toBeVisible()
      const missing = within(screen.getByRole('row', { name: /formatted-200/ }))
      // A missing run has no status, runtime, token count or trigger.
      expect(missing.getAllByRole('cell', { name: 'N/A' })).toHaveLength(4)
    })
  })

  describe('Token Display', () => {
    it('should display total tokens', () => {
      const logs = createMockLogsResponse([
        createMockWorkflowLog({
          workflow_run: createMockWorkflowRun({ total_tokens: 12345 }),
        }),
      ])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      expect(screen.getByText('12345')).toBeInTheDocument()
    })
  })

  describe('Empty State', () => {
    it('spans all workflow columns with the empty state', async () => {
      const logs = createMockLogsResponse([])

      render(
        <WorkflowAppLogList logs={logs} appDetail={createMockApp()} onRefresh={defaultOnRefresh} />,
      )

      const emptyCell = await screen.findByRole('cell', {
        name: /appLog\.table\.empty\.element\.title/,
      })
      expect(emptyCell).toHaveAttribute('colspan', '6')
    })
  })
})
