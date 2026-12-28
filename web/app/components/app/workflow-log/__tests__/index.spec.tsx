import type {
  AppDetailWithSite,
  AppMode,
  GetAppsByAppIdWorkflowAppLogsData,
  WorkflowAppLogPaginationResponse,
  WorkflowAppLogPartialResponse,
  WorkflowRunForLogResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { ILogsProps } from '../index'
import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { act, waitFor as rtlWaitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import dayjs from 'dayjs'
import { APP_PAGE_LIMIT } from '@/config'
import { WorkflowRunTriggeredFrom } from '@/models/log'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { render as renderWithoutRouter } from '@/test/console/render'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { createRouterTestRenderer } from '@/test/navigation'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'

const render = createRouterTestRenderer(renderWithoutRouter)
const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, vi.isFakeTimers() ? options : { interval: 1, ...options })

const mockPlanState = vi.hoisted(() => ({
  value: 'unrestricted' as CloudSandboxPlanState,
}))

type WorkflowLogsInput = {
  params: { app_id: string }
  query?: GetAppsByAppIdWorkflowAppLogsData['query']
}

const mockedUseWorkflowLogs =
  vi.fn<(input: WorkflowLogsInput) => Promise<WorkflowAppLogPaginationResponse>>()

vi.mock('@/features/logs/filters/cloud-sandbox-retention', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('@/features/logs/filters/cloud-sandbox-retention')>()
  return {
    ...actual,
    useCloudSandboxPlanStatus: () => mockPlanState.value,
  }
})

vi.mock('../../log/retention-upgrade-notice', () => ({
  RetentionUpgradeNotice: () => <div>retention-upgrade-notice</div>,
}))

// Mock the Run component to avoid complex dependencies
vi.mock('@/app/components/workflow/run', () => ({
  default: ({ runDetailUrl, tracingListUrl }: { runDetailUrl: string; tracingListUrl: string }) => (
    <div data-testid="workflow-run">
      <span data-testid="run-detail-url">{runDetailUrl}</span>
      <span data-testid="tracing-list-url">{tracingListUrl}</span>
    </div>
  ),
}))

const mockTrackEvent = vi.fn()
vi.mock('@/app/components/base/amplitude/utils', () => ({
  trackEvent: (...args: unknown[]) => mockTrackEvent(...args),
}))

const renderWithQueryClient = (ui: React.ReactElement) => {
  const { wrapper: QueryWrapper } = createConsoleQueryWrapper()
  const { wrapper: NuqsWrapper } = createNuqsTestWrapper()
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryWrapper>
      <NuqsWrapper>{children}</NuqsWrapper>
    </QueryWrapper>
  )

  return render(ui, { wrapper })
}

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

const getMockCallParams = () => {
  const input = mockedUseWorkflowLogs.mock.calls.at(-1)?.[0]
  return input && { appId: input.params.app_id, params: input.query }
}

describe('Logs Container', () => {
  const defaultProps: ILogsProps = {
    appDetail: createMockApp(),
  }

  beforeEach(() => {
    vi.clearAllMocks()
    mockPlanState.value = 'unrestricted'
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  describe('Loading State', () => {
    it('keeps the workflow header visible while logs load', () => {
      mockedUseWorkflowLogs.mockReturnValue(new Promise(() => {}))

      renderWithQueryClient(<Logs {...defaultProps} />)

      const table = within(screen.getByRole('table'))
      expect(
        table.getByRole('columnheader', { name: 'appLog.table.header.startTime' }),
      ).toBeVisible()
      expect(table.getByRole('rowgroup', { busy: true })).toBeInTheDocument()
    })
  })

  describe('Empty State', () => {
    it('shows the empty state under the workflow header when there are no logs', async () => {
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))

      renderWithQueryClient(<Logs {...defaultProps} />)

      const table = within(screen.getByRole('table'))
      expect(await table.findByText('appLog.table.empty.element.title')).toBeVisible()
      expect(
        table.getByRole('columnheader', { name: 'appLog.table.header.startTime' }),
      ).toBeVisible()
      expect(table.queryByRole('rowgroup', { busy: true })).not.toBeInTheDocument()
    })
  })

  describe('Data Fetching', () => {
    it('should call useWorkflowLogs with correct appId and default params', async () => {
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))

      renderWithQueryClient(<Logs {...defaultProps} />)

      await waitFor(() => expect(mockedUseWorkflowLogs).toHaveBeenCalled())
      const callArg = getMockCallParams()
      expect(callArg?.params).toHaveProperty('created_at__after')
      expect(callArg?.params).toHaveProperty('created_at__before')
      expect(callArg?.params).not.toHaveProperty('status')
      expect(callArg).toMatchObject({
        appId: defaultProps.appDetail.id,
        params: expect.objectContaining({
          page: 1,
          detail: true,
          limit: APP_PAGE_LIMIT,
        }),
      })
    })
  })

  describe('Filter Integration', () => {
    it('should update query when selecting status filter', async () => {
      vi.useFakeTimers({
        toFake: ['Date', 'setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      const user = userEvent.setup({ delay: null })
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))

      renderWithQueryClient(<Logs {...defaultProps} />)

      await user.click(
        screen.getByRole('combobox', { name: 'appLog.table.header.status appLog.status.all' }),
      )
      await user.click(await screen.findByText('appLog.status.succeeded'))
      await act(async () => vi.advanceTimersByTimeAsync(500))

      await waitFor(() => {
        const lastCall = getMockCallParams()
        expect(lastCall?.params).toMatchObject({
          status: 'succeeded',
        })
      })
    })

    it('should update query when selecting period filter', async () => {
      vi.useFakeTimers({
        toFake: ['Date', 'setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      const user = userEvent.setup({ delay: null })
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))

      renderWithQueryClient(<Logs {...defaultProps} />)

      await user.click(screen.getByText('appLog.filter.period.last7days'))
      await user.click(await screen.findByText('appLog.filter.period.allTime'))
      await act(async () => vi.advanceTimersByTimeAsync(500))

      await waitFor(() => {
        const lastCall = getMockCallParams()
        expect(lastCall?.params).not.toHaveProperty('created_at__after')
        expect(lastCall?.params).not.toHaveProperty('created_at__before')
      })
    })

    it('should start each period on the current date after the page stays open past midnight', async () => {
      vi.useFakeTimers({
        toFake: ['Date', 'setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      try {
        const user = userEvent.setup({ delay: null })
        mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))
        renderWithQueryClient(<Logs {...defaultProps} />)
        const selectPeriod = async (current: string, next: string) => {
          await user.click(
            screen.getByRole('combobox', { name: `appLog.filter.period.${current}` }),
          )
          await user.click(await screen.findByText(`appLog.filter.period.${next}`))
          await act(async () => vi.advanceTimersByTimeAsync(500))
        }
        const expectStart = (date: string) =>
          waitFor(() =>
            expect(getMockCallParams()?.params?.created_at__after).toBe(`${date}T00:00:00Z`),
          )

        // The page has been open since earlier days; each request uses the date of the request.
        vi.setSystemTime(new Date('2026-12-01T09:00:00Z'))
        await selectPeriod('last7days', 'monthToDate')
        await expectStart('2026-12-01')
        await selectPeriod('monthToDate', 'quarterToDate')
        await expectStart('2026-10-01')
        await selectPeriod('quarterToDate', 'last3months')
        await expectStart('2026-09-01')

        vi.setSystemTime(new Date('2027-01-01T09:00:00Z'))
        await selectPeriod('last3months', 'yearToDate')
        await expectStart('2027-01-01')

        // Twelve months before February 29 is the last day of the shorter February.
        vi.setSystemTime(new Date('2028-02-29T09:00:00Z'))
        await selectPeriod('yearToDate', 'last12months')
        await expectStart('2027-02-28')
      } finally {
        vi.useRealTimers()
      }
    })

    it('should query the last 30 days when a Sandbox user selects the longest period', async () => {
      vi.useFakeTimers({
        toFake: ['Date', 'setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      const user = userEvent.setup({ delay: null })
      mockPlanState.value = 'sandbox'
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))

      renderWithQueryClient(<Logs {...defaultProps} />)

      await user.click(screen.getByText('appLog.filter.period.last7days'))
      await user.click(await screen.findByText('appLog.filter.period.last30days'))
      await act(async () => vi.advanceTimersByTimeAsync(500))

      expect(
        screen.getByRole('combobox', { name: 'appLog.filter.period.last30days' }),
      ).toBeInTheDocument()
      await waitFor(() => {
        const params = getMockCallParams()?.params
        expect(
          dayjs(String(params?.created_at__before)).diff(String(params?.created_at__after), 'day'),
        ).toBe(30)
      })
    })

    it('should update query when typing keyword', async () => {
      vi.useFakeTimers({
        toFake: ['Date', 'setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      const user = userEvent.setup({ delay: null })
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([], 0))

      renderWithQueryClient(<Logs {...defaultProps} />)

      const searchInput = screen.getByPlaceholderText('common.operation.search')
      await user.type(searchInput, 'test-keyword')
      await act(async () => vi.advanceTimersByTimeAsync(500))

      await waitFor(() => {
        const lastCall = getMockCallParams()
        expect(lastCall?.params).toMatchObject({
          keyword: 'test-keyword',
        })
      })
    })
  })

  describe('Pagination', () => {
    it('hides pagination when all ten logs fit on the smallest page', async () => {
      const logs = Array.from({ length: 10 }, (_, i) => createMockWorkflowLog({ id: `log-${i}` }))
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse(logs))

      renderWithQueryClient(<Logs {...defaultProps} />)

      await screen.findAllByText('Test User')
      expect(screen.queryByRole('navigation', { name: 'Pagination' })).not.toBeInTheDocument()
    })

    it('requests page one directly when increasing the page size on the last page', async () => {
      const user = userEvent.setup({ delay: null })
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([createMockWorkflowLog()], 40))

      renderWithQueryClient(<Logs {...defaultProps} />)

      await user.click(await screen.findByRole('button', { name: 'Go to page 4' }))
      await user.click(screen.getByRole('radio', { name: '50' }))
      expect(mockedUseWorkflowLogs.mock.calls.map(([input]) => input.query)).toMatchObject([
        { page: 1, limit: 10 },
        { page: 4, limit: 10 },
        { page: 1, limit: 50 },
      ])

      await user.click(screen.getByRole('radio', { name: '10' }))
      expect(screen.getByRole('button', { name: 'Go to page 4' })).toBeInTheDocument()
    })

    it('keeps previous logs visible and blocks pagination until the new page arrives', async () => {
      const user = userEvent.setup({ delay: null })
      const page1Logs = [
        createMockWorkflowLog({
          id: 'wf-log-1',
          workflow_run: createMockWorkflowRun({ total_tokens: 111 }),
        }),
      ]
      let resolvePage2!: (value: ReturnType<typeof createMockLogsResponse>) => void
      const page2Deferred = new Promise<ReturnType<typeof createMockLogsResponse>>((resolve) => {
        resolvePage2 = resolve
      })

      mockedUseWorkflowLogs
        .mockResolvedValueOnce(createMockLogsResponse(page1Logs, 30))
        .mockReturnValueOnce(page2Deferred)
        .mockResolvedValueOnce(createMockLogsResponse(page1Logs, APP_PAGE_LIMIT + 5))

      renderWithQueryClient(<Logs {...defaultProps} />)

      expect(await screen.findByText('111')).toBeInTheDocument()

      await user.click(screen.getByRole('button', { name: 'common.pagination.next' }))
      await waitFor(() => expect(getMockCallParams()?.params?.page).toBe(2))

      expect(screen.getByText('111')).toBeInTheDocument()
      expect(
        within(screen.getByRole('rowgroup', { busy: true })).getAllByRole('row', { hidden: true }),
      ).toHaveLength(1)
      const pagination = screen.getByRole('navigation', { name: 'Pagination' })
      const pageSize = within(pagination).getByRole('radio', { name: '50' })
      await user.click(within(pagination).getByRole('button', { name: 'Go to page 3' }))
      await user.click(pageSize)
      expect(mockedUseWorkflowLogs).toHaveBeenCalledTimes(2)
      expect(pagination).toHaveAttribute('aria-busy', 'true')

      resolvePage2(
        createMockLogsResponse(
          [
            createMockWorkflowLog({
              id: 'wf-log-2',
              workflow_run: createMockWorkflowRun({ total_tokens: 222 }),
            }),
          ],
          APP_PAGE_LIMIT + 5,
        ),
      )

      expect(await screen.findByText('222')).toBeInTheDocument()
      expect(screen.queryByText('111')).not.toBeInTheDocument()
      expect(screen.queryByRole('rowgroup', { busy: true })).not.toBeInTheDocument()
      expect(pagination).not.toHaveAttribute('aria-busy')
      await user.click(pageSize)
      expect(getMockCallParams()?.params).toMatchObject({ page: 1, limit: 50 })
    })

    it('shows loading instead of the empty state while a filter that follows an empty one loads', async () => {
      vi.useFakeTimers({
        toFake: ['Date', 'setTimeout', 'clearTimeout'],
        shouldAdvanceTime: true,
        advanceTimeDelta: 1,
      })
      const user = userEvent.setup({ delay: null })
      let resolveSucceeded!: (value: ReturnType<typeof createMockLogsResponse>) => void
      mockedUseWorkflowLogs
        .mockResolvedValueOnce(createMockLogsResponse([], 0))
        .mockReturnValueOnce(
          new Promise((resolve) => {
            resolveSucceeded = resolve
          }),
        )

      renderWithQueryClient(<Logs {...defaultProps} />)
      expect(await screen.findByText('appLog.table.empty.element.title')).toBeInTheDocument()

      await user.click(
        screen.getByRole('combobox', { name: 'appLog.table.header.status appLog.status.all' }),
      )
      await user.click(await screen.findByText('appLog.status.succeeded'))
      await act(async () => vi.advanceTimersByTimeAsync(500))
      await waitFor(() => expect(getMockCallParams()?.params?.status).toBe('succeeded'))

      expect(screen.getByRole('rowgroup', { busy: true })).toBeInTheDocument()
      expect(screen.queryByText('appLog.table.empty.element.title')).not.toBeInTheDocument()

      resolveSucceeded(
        createMockLogsResponse([
          createMockWorkflowLog({ workflow_run: createMockWorkflowRun({ total_tokens: 333 }) }),
        ]),
      )
      expect(await screen.findByText('333')).toBeInTheDocument()
    })

    it('does not retain previous app workflow logs when switching appDetail.id', async () => {
      mockedUseWorkflowLogs
        .mockResolvedValueOnce(
          createMockLogsResponse(
            [
              createMockWorkflowLog({
                id: 'wf-app-1',
                workflow_run: createMockWorkflowRun({ total_tokens: 777 }),
              }),
            ],
            1,
          ),
        )
        .mockReturnValueOnce(new Promise(() => {}))

      const { rerender } = renderWithQueryClient(
        <Logs appDetail={createMockApp({ id: 'wf-app-one' })} />,
      )
      expect(await screen.findByText('777')).toBeInTheDocument()

      rerender(<Logs appDetail={createMockApp({ id: 'wf-app-two' })} />)

      await waitFor(() => expect(screen.queryByText('777')).not.toBeInTheDocument())
      expect(screen.getByRole('rowgroup', { busy: true })).toBeInTheDocument()
    })
  })

  describe('List Rendering', () => {
    it('shows the logs documentation link alongside the workflow results', async () => {
      mockedUseWorkflowLogs.mockResolvedValue(
        createMockLogsResponse(
          [
            createMockWorkflowLog({
              workflow_run: createMockWorkflowRun({
                status: 'succeeded',
                total_tokens: 500,
              }),
            }),
          ],
          1,
        ),
      )

      renderWithQueryClient(<Logs {...defaultProps} />)

      expect(await screen.findByText('appLog.status.succeeded')).toBeInTheDocument()
      expect(await screen.findByText('500')).toBeInTheDocument()
      expect(screen.getByRole('link', { name: /common\.operation\.learnMore/ })).toHaveAttribute(
        'href',
        expect.stringMatching(/\/use-dify\/monitor\/logs$/),
      )
      expect(screen.queryByRole('rowgroup', { busy: true })).not.toBeInTheDocument()
    })
  })

  describe('Edge Cases', () => {
    it('should handle different app modes', async () => {
      mockedUseWorkflowLogs.mockResolvedValue(createMockLogsResponse([createMockWorkflowLog()], 1))

      const chatApp = createMockApp({ mode: 'advanced-chat' as AppMode })

      renderWithQueryClient(<Logs appDetail={chatApp} />)

      await screen.findByText('Test User')
      expect(screen.queryByText('appLog.table.header.triggered_from')).not.toBeInTheDocument()
    })
  })
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflowAppLogs.get': (input) => mockedUseWorkflowLogs(input),
    }),
  }
})
