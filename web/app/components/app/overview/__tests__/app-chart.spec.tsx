import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { renderWithConsoleQuery as render } from '@/test/console/render'
import Chart, { AppCharts } from '../app-chart'

const reactEChartsMock = vi.fn()
vi.mock('echarts-for-react/lib/core', () => ({
  default: (props: { option: unknown; opts?: unknown }) => {
    reactEChartsMock(props)
    return <div role="img" aria-label="Chart" />
  },
}))

const { request } = vi.hoisted(() => ({ request: vi.fn<(url: string) => Promise<Response>>() }))
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request,
}))

beforeEach(() => {
  request.mockReset()
})

describe('app-chart', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    reactEChartsMock.mockClear()
  })

  describe('Chart', () => {
    it('should render cost summaries with token pricing details', () => {
      render(
        <Chart
          basicInfo={{
            title: 'Cost title',
            explanation: 'Cost explanation',
            timePeriod: 'Last 7 days',
          }}
          chartType="costs"
          chartData={{
            data: [
              { date: 'Jan 1, 2024', count: 100, total_price: 1.25 },
              { date: 'Jan 2, 2024', count: 200, total_price: 2.5 },
            ],
          }}
        />,
      )

      expect(screen.getByText('300')).toBeInTheDocument()
      expect(screen.getByText(/\$3\.7500/)).toBeInTheDocument()
      expect(screen.getByRole('img', { name: 'Chart' })).toBeInTheDocument()
    })
  })
})

type RequestArgs = [url: string, init: RequestInit, options: { request: Request }]

/** Leaves every statistics request open, to be answered by its path and query. */
function holdStatistics() {
  const held: Array<{ url: URL; respond: (data: object[]) => Promise<void> }> = []
  request.mockImplementation(
    (...args) =>
      new Promise<Response>((resolve) => {
        const [, , options] = args as unknown as RequestArgs
        held.push({
          url: new URL(options.request.url),
          respond: (data) => act(async () => resolve(Response.json({ data }))),
        })
      }),
  )
  return held
}

const messages = () => screen.getByRole('region', { name: /analysis.totalMessages.title/ })
const lastWeek = {
  name: 'Last week',
  query: { start: '2026-10-08 00:00', end: '2026-10-15 23:59' },
}

it('starts workflow statistics together and reveals each chart as its response arrives', async () => {
  const held = holdStatistics()
  render(<AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />)
  await waitFor(() => expect(held).toHaveLength(4))
  expect(screen.getAllByRole('region', { busy: true })).toHaveLength(4)
  expect(screen.queryByRole('img', { name: 'Chart' })).not.toBeInTheDocument()

  await held.find(({ url }) => url.pathname.endsWith('/daily-conversations'))!.respond([])

  await waitFor(() => expect(within(messages()).getByRole('img', { name: 'Chart' })).toBeVisible())
  expect(messages()).not.toHaveAttribute('aria-busy')
  expect(screen.getAllByRole('region', { busy: true })).toHaveLength(3)
})

it('keeps the charts of the previous time range until the new ones arrive', async () => {
  request.mockImplementation(async () => Response.json({ data: [{ date: '2026-10-15', runs: 5 }] }))
  const { rerender } = render(
    <AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />,
  )
  await waitFor(() => expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4))
  expect(within(messages()).getByText('5')).toBeInTheDocument()
  expect(screen.queryByRole('region', { busy: true })).not.toBeInTheDocument()

  const held = holdStatistics()
  rerender(<AppCharts id="app-1" appMode="workflow" period={lastWeek} />)
  await waitFor(() => expect(held).toHaveLength(4))
  expect(within(messages()).getByText('5')).toBeInTheDocument()
  expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4)
  expect(screen.getAllByRole('region', { busy: true })).toHaveLength(4)

  await held
    .find(({ url }) => url.pathname.endsWith('/daily-conversations'))!
    .respond([{ date: '2026-10-15', runs: 9 }])
  await waitFor(() => expect(within(messages()).getByText('9')).toBeVisible())
  expect(messages()).not.toHaveAttribute('aria-busy')
  expect(screen.getAllByRole('region', { busy: true })).toHaveLength(3)
})

it('does not draw zeros for a new time range while the previous one was empty', async () => {
  request.mockImplementation(async () => Response.json({ data: [] }))
  const { rerender } = render(
    <AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />,
  )
  await waitFor(() => expect(within(messages()).getByText('0')).toBeInTheDocument())

  const held = holdStatistics()
  rerender(<AppCharts id="app-1" appMode="workflow" period={lastWeek} />)
  await waitFor(() => expect(held).toHaveLength(4))
  expect(within(messages()).queryByText('0')).not.toBeInTheDocument()
  expect(screen.queryByRole('img', { name: 'Chart' })).not.toBeInTheDocument()
  expect(messages()).toHaveAttribute('aria-busy', 'true')
})

it('does not show the charts of the previous app while another app loads', async () => {
  request.mockImplementation(async () => Response.json({ data: [{ date: '2026-10-15', runs: 5 }] }))
  const { rerender } = render(
    <AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />,
  )
  await waitFor(() => expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4))
  expect(within(messages()).getByText('5')).toBeInTheDocument()

  const held = holdStatistics()
  rerender(<AppCharts id="app-2" appMode="workflow" period={lastWeek} />)
  await waitFor(() => expect(held).toHaveLength(4))
  expect(within(messages()).queryByText('5')).not.toBeInTheDocument()
  expect(screen.queryByRole('img', { name: 'Chart' })).not.toBeInTheDocument()
})

it('renders zero-valued charts for an empty statistics response', async () => {
  request.mockImplementation(async () => Response.json({ data: [] }))
  render(<AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />)
  await waitFor(() => expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4))
  expect(within(messages()).getByText('0')).toBeInTheDocument()
  expect(within(messages()).queryByRole('alert')).not.toBeInTheDocument()
})

it('recovers failed statistics through retry after the batch settles', async () => {
  request.mockImplementation(async () => Response.json({ message: 'Unavailable' }, { status: 503 }))
  render(<AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />)
  const retries = () => screen.getAllByRole('button', { name: 'common.errorBoundary.tryAgain' })
  await waitFor(() => expect(retries()).toHaveLength(4))
  expect(screen.queryByRole('region', { busy: true })).not.toBeInTheDocument()
  request.mockImplementation(async () => Response.json({ data: [] }))
  const user = userEvent.setup()
  await user.click(retries()[0]!)
  await waitFor(() => expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4))
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('retains loaded charts when a background statistics refresh fails', async () => {
  request.mockImplementation(async () => Response.json({ data: [] }))
  const { queryClient } = render(
    <AppCharts id="app-1" appMode="workflow" period={{ name: 'Today' }} />,
  )
  await waitFor(() => expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4))
  request.mockImplementation(async () =>
    Response.json({ message: 'Refresh unavailable' }, { status: 503 }),
  )
  await act(async () => {
    await queryClient.invalidateQueries({
      queryKey: consoleQuery.apps.byAppId.workflow.statistics.key(),
    })
  })
  expect(screen.getAllByRole('img', { name: 'Chart' })).toHaveLength(4)
  expect(screen.queryByRole('region', { busy: true })).not.toBeInTheDocument()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it.each([
  { source: 'a preset', end: '2026-11-09 23:59' },
  { source: 'a custom end date', end: '2026-11-09 00:00' },
])('requests statistics through the whole selected end date from $source', async ({ end }) => {
  request.mockImplementation(async () => Response.json({ data: [] }))
  render(
    <AppCharts
      id="app-1"
      appMode="chat"
      period={{ name: 'Nov 3 - Nov 9', query: { start: '2026-11-03 00:00', end } }}
    />,
  )

  await waitFor(() => expect(request).toHaveBeenCalled())
  for (const [url] of request.mock.calls) {
    const params = new URL(url, 'http://localhost').searchParams
    expect(params.get('start')).toBe('2026-11-03 00:00')
    expect(params.get('end')).toBe('2026-11-10 00:00')
  }
})
