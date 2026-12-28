import type { CloudSandboxPlanState } from '@/features/logs/filters/log-time-range'
import { act, waitFor as rtlWaitFor, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import dayjs from 'dayjs'
import { useState } from 'react'
import { APP_PAGE_LIMIT } from '@/config'
import { renderWithConsoleQuery } from '@/test/console/render'
import { runDebouncedUserInteraction } from '@/test/debounce'
import { createDeferred } from '@/test/deferred'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createReactI18nextMock } from '@/test/i18n-mock'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import Logs from '../index'

const render = (ui: React.ReactElement, searchParams = '') => {
  const { wrapper: UrlState, onUrlUpdate } = createNuqsTestWrapper({
    searchParams,
    hasMemory: true,
  })
  return { ...renderWithConsoleQuery(<UrlState>{ui}</UrlState>), onUrlUpdate }
}

const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, vi.isFakeTimers() ? options : { interval: 1, ...options })

vi.mock('react-i18next', () => {
  const mock = createReactI18nextMock()
  return {
    ...mock,
    useTranslation: (...args: Parameters<typeof mock.useTranslation>) => ({
      ...mock.useTranslation(...args),
      ready: true,
    }),
  }
})

vi.mock('@/context/i18n', () => ({
  useDocLink: () => (path: string) => `https://docs.example.com${path}`,
}))

const getChatConversations = vi.fn()
const getCompletionConversations = vi.fn()
const mockPlanState = vi.hoisted(() => ({
  value: 'unrestricted' as CloudSandboxPlanState,
}))

vi.mock('@/features/logs/filters/cloud-sandbox-retention', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('@/features/logs/filters/cloud-sandbox-retention')>()
  return {
    ...actual,
    useCloudSandboxPlanStatus: () => mockPlanState.value,
  }
})

vi.mock('../retention-upgrade-notice', () => ({
  RetentionUpgradeNotice: () => <div>retention-upgrade-notice</div>,
}))

describe('Logs', () => {
  beforeEach(() => {
    mockPlanState.value = 'unrestricted'
    getChatConversations.mockReturnValue(new Promise(() => {}))
    getCompletionConversations.mockReturnValue(new Promise(() => {}))
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('should request chat conversations and show a loading state before data arrives', () => {
    render(<Logs appDetail={createAppDetailFixture({ id: 'app-1', mode: 'chat' })} />)

    expect(getChatConversations).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { app_id: 'app-1' },
      }),
    )
    expect(screen.getByRole('heading', { name: /(?:^|\.)title(?=$|:)/ })).toBeInTheDocument()
    expect(screen.getByText(/(?:^|\.)description(?=$|:)/)).toBeInTheDocument()
    expect(
      screen.getByRole('link', { name: /(?:^|\.)operation\.learnMore(?=$|:| )/ }),
    ).toHaveAttribute('href', 'https://docs.example.com/use-dify/monitor/logs')
    expect(screen.getByText('retention-upgrade-notice')).toBeInTheDocument()
    expect(screen.getByRole('rowgroup', { busy: true })).toBeInTheDocument()
  })

  it('should render the empty state for completion apps without logs', async () => {
    getCompletionConversations.mockResolvedValue({
      total: 0,
      data: [],
      page: 1,
      limit: APP_PAGE_LIMIT,
      has_more: false,
    })

    render(<Logs appDetail={createAppDetailFixture({ id: 'app-2', mode: 'completion' })} />)

    expect(getCompletionConversations).toHaveBeenCalledWith(
      expect.objectContaining({
        params: { app_id: 'app-2' },
      }),
    )
    expect(await screen.findByText('appLog.table.empty.element.title')).toBeInTheDocument()
    expect(screen.queryByRole('rowgroup', { busy: true })).not.toBeInTheDocument()
  })

  it('syncs the page with the URL and resets it when the page size changes', async () => {
    const user = userEvent.setup({ delay: null })
    getChatConversations.mockResolvedValue({
      total: 40,
      data: [],
      page: 1,
      limit: APP_PAGE_LIMIT,
      has_more: false,
    })

    const { onUrlUpdate } = render(
      <Logs appDetail={createAppDetailFixture({ id: 'app-3', mode: 'chat' })} />,
    )

    await user.click(await screen.findByRole('button', { name: 'Go to page 4' }))

    await waitFor(() =>
      expect(onUrlUpdate).toHaveBeenCalledWith(
        expect.objectContaining({
          queryString: '?page=4',
          options: expect.objectContaining({ shallow: true }),
        }),
      ),
    )
    expect(getChatConversations.mock.calls.at(-1)?.[0].query).toMatchObject({ page: 4, limit: 10 })
    getChatConversations.mockClear()

    await user.click(screen.getByRole('radio', { name: '50' }))
    await waitFor(() =>
      expect(onUrlUpdate.mock.calls.at(-1)?.[0].searchParams.has('page')).toBe(false),
    )
    expect(getChatConversations).toHaveBeenCalledOnce()
    expect(getChatConversations.mock.calls[0]?.[0].query).toMatchObject({ page: 1, limit: 50 })

    await user.click(screen.getByRole('radio', { name: '10' }))
    expect(screen.getByRole('button', { name: 'Go to page 4' })).toBeInTheDocument()
  })

  it('keeps a typed Chatflow search focused and requests the first page once the keyword settles', async () => {
    const { onUrlUpdate } = render(
      <Logs appDetail={createAppDetailFixture({ id: 'chatflow-search', mode: 'advanced-chat' })} />,
      '?page=2',
    )
    expect(getChatConversations.mock.calls.at(-1)?.[0].query.page).toBe(2)
    getChatConversations.mockClear()

    const search = screen.getByRole('searchbox', { name: /common\.operation\.search/ })
    await runDebouncedUserInteraction(500, async (user) => {
      await user.type(search, 'invoice')
      expect(search).toHaveValue('invoice')
      expect(search).toHaveFocus()
      expect(getChatConversations).not.toHaveBeenCalled()
      expect(onUrlUpdate).not.toHaveBeenCalled()
    })

    expect(getChatConversations).toHaveBeenCalledTimes(1)
    expect(getChatConversations.mock.calls[0]?.[0].query).toMatchObject({
      page: 1,
      keyword: 'invoice',
    })
    expect(onUrlUpdate).toHaveBeenCalledOnce()
    expect(onUrlUpdate.mock.calls[0]?.[0].searchParams.has('page')).toBe(false)
    expect(search).toHaveFocus()
  })

  it('should query the last 30 days when a Sandbox user selects the longest period', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    mockPlanState.value = 'sandbox'
    getChatConversations.mockResolvedValue({
      total: 0,
      data: [],
      page: 1,
      limit: APP_PAGE_LIMIT,
      has_more: false,
    })

    render(
      <Logs
        appDetail={createAppDetailFixture({
          id: 'app-sandbox-last-30-days',
          mode: 'chat' as const,
        })}
      />,
    )

    await user.click(
      await screen.findByRole('combobox', { name: /appLog\.filter\.period\.last7days/ }),
    )
    await user.click(await screen.findByText(/appLog\.filter\.period\.last30days/))
    await act(async () => vi.advanceTimersByTimeAsync(500))

    expect(
      await screen.findByRole('combobox', { name: /appLog\.filter\.period\.last30days/ }),
    ).toBeInTheDocument()
    await waitFor(() =>
      expect(getChatConversations.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          query: expect.objectContaining({
            start: dayjs().subtract(30, 'day').startOf('day').format('YYYY-MM-DD HH:mm'),
            end: dayjs().endOf('day').format('YYYY-MM-DD HH:mm'),
          }),
        }),
      ),
    )
  })

  it('should start each period on the current date after the page stays open past midnight', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    try {
      const user = userEvent.setup({ delay: null })
      getChatConversations.mockResolvedValue({
        total: 0,
        data: [],
        page: 1,
        limit: APP_PAGE_LIMIT,
        has_more: false,
      })
      render(
        <Logs
          appDetail={createAppDetailFixture({ id: 'app-past-midnight', mode: 'chat' as const })}
        />,
      )
      const selectPeriod = async (current: string, next: string) => {
        await user.click(
          await screen.findByRole('combobox', {
            name: new RegExp(`appLog\\.filter\\.period\\.${current}`),
          }),
        )
        await user.click(await screen.findByText(new RegExp(`appLog\\.filter\\.period\\.${next}`)))
        await act(async () => vi.advanceTimersByTimeAsync(500))
      }
      const expectStart = (start: string) =>
        waitFor(() =>
          expect(getChatConversations.mock.calls.at(-1)?.[0]).toEqual(
            expect.objectContaining({ query: expect.objectContaining({ start }) }),
          ),
        )

      // The page has been open since earlier days; each request uses the date of the request.
      vi.setSystemTime(new Date(2026, 11, 1, 9))
      await selectPeriod('last7days', 'monthToDate')
      await expectStart('2026-12-01 00:00')
      await selectPeriod('monthToDate', 'quarterToDate')
      await expectStart('2026-10-01 00:00')
      await selectPeriod('quarterToDate', 'last3months')
      await expectStart('2026-09-01 00:00')

      vi.setSystemTime(new Date(2027, 0, 1, 9))
      await selectPeriod('last3months', 'yearToDate')
      await expectStart('2027-01-01 00:00')

      // Twelve months before February 29 is the last day of the shorter February.
      vi.setSystemTime(new Date(2028, 1, 29, 9))
      await selectPeriod('yearToDate', 'last12months')
      await expectStart('2027-02-28 00:00')
    } finally {
      vi.useRealTimers()
    }
  })

  it('should use today when a cached period is unavailable to a Sandbox workspace', async () => {
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'clearTimeout'],
      shouldAdvanceTime: true,
      advanceTimeDelta: 1,
    })
    const user = userEvent.setup({ delay: null })
    const appDetail = createAppDetailFixture({
      id: 'app-period-transition',
      mode: 'chat' as const,
    })
    getChatConversations.mockResolvedValue({
      total: 0,
      data: [],
      page: 1,
      limit: APP_PAGE_LIMIT,
      has_more: false,
    })

    const unrestrictedRender = render(<Logs appDetail={appDetail} />)

    await user.click(
      await screen.findByRole('combobox', { name: /appLog\.filter\.period\.last7days/ }),
    )
    await user.click(await screen.findByText(/appLog\.filter\.period\.allTime/))
    await act(async () => vi.advanceTimersByTimeAsync(500))
    await waitFor(() =>
      expect(getChatConversations.mock.calls.at(-1)?.[0]).toEqual(
        expect.objectContaining({
          query: expect.not.objectContaining({
            start: expect.anything(),
            end: expect.anything(),
          }),
        }),
      ),
    )
    unrestrictedRender.unmount()

    mockPlanState.value = 'sandbox'
    render(<Logs appDetail={appDetail} />)

    expect(
      await screen.findByRole('combobox', { name: /appLog\.filter\.period\.today/ }),
    ).toBeInTheDocument()
    expect(getChatConversations.mock.calls.at(-1)?.[0]).toEqual(
      expect.objectContaining({
        query: expect.objectContaining({
          start: dayjs().startOf('day').format('YYYY-MM-DD HH:mm'),
          end: expect.any(String),
        }),
      }),
    )
  })

  it('keeps page 1 chat logs in the DOM without skeleton flash while page 2 is pending', async () => {
    const user = userEvent.setup({ delay: null })
    const makeConversation = (id: string, name: string) => ({
      from_source: 'api',
      status: 'normal',
      summary: '',
      id,
      name,
      from_account_name: 'demo-user',
      read_at: null,
      message_count: 2,
      user_feedback_stats: { like: 0, dislike: 0 },
      admin_feedback_stats: { like: 0, dislike: 0 },
      updated_at: 1710000000,
      created_at: 1710000000,
      annotated: false,
    })
    const page2Deferred = createDeferred<{
      has_more: boolean
      limit: number
      page: number
      total: number
      data: ReturnType<typeof makeConversation>[]
    }>()
    getChatConversations.mockImplementation((input?: { query?: { page?: number } }) => {
      if (input?.query?.page === 2) return page2Deferred.promise
      return Promise.resolve({
        has_more: true,
        limit: APP_PAGE_LIMIT,
        page: 1,
        total: APP_PAGE_LIMIT + 5,
        data: [makeConversation('conv-page-1', 'Page 1 conversation')],
      })
    })

    render(<Logs appDetail={createAppDetailFixture({ id: 'app-paging', mode: 'chat' })} />)

    expect(await screen.findByText('Page 1 conversation')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Go to page 2' }))
    await waitFor(() =>
      expect(getChatConversations).toHaveBeenCalledWith(
        expect.objectContaining({
          query: expect.objectContaining({ page: 2 }),
        }),
      ),
    )

    // Page 1 rows must stay rendered (no skeleton flash) while page 2 is pending.
    expect(screen.getByText('Page 1 conversation')).toBeInTheDocument()
    const tbody = screen.getByRole('table').querySelector('tbody')
    expect(tbody).toHaveAttribute('aria-busy', 'true')
    expect(
      within(screen.getByRole('rowgroup', { busy: true })).getAllByRole('row', { hidden: true }),
    ).toHaveLength(1)
    expect(tbody).toHaveClass('opacity-60')
    expect(screen.getByRole('button', { name: 'Go to page 1' })).toBeInTheDocument()

    await act(async () => {
      page2Deferred.resolve({
        has_more: false,
        limit: APP_PAGE_LIMIT,
        page: 2,
        total: APP_PAGE_LIMIT + 5,
        data: [makeConversation('conv-page-2', 'Page 2 conversation')],
      })
    })

    expect(await screen.findByText('Page 2 conversation')).toBeInTheDocument()
    expect(screen.queryByText('Page 1 conversation')).not.toBeInTheDocument()
    expect(screen.getByRole('table').querySelector('tbody')).not.toHaveAttribute('aria-busy')
  })

  it('keeps existing chat logs visible while keyword filter request is pending', async () => {
    const makeConversation = (id: string, name: string) => ({
      from_source: 'api',
      status: 'normal',
      summary: '',
      id,
      name,
      from_account_name: 'demo-user',
      read_at: null,
      message_count: 1,
      user_feedback_stats: { like: 0, dislike: 0 },
      admin_feedback_stats: { like: 0, dislike: 0 },
      updated_at: 1710000000,
      created_at: 1710000000,
      annotated: false,
    })
    const searchDeferred = createDeferred<{
      has_more: boolean
      limit: number
      page: number
      total: number
      data: ReturnType<typeof makeConversation>[]
    }>()
    getChatConversations.mockImplementation((input?: { query?: { keyword?: string } }) => {
      if (input?.query?.keyword === 'alpha') return searchDeferred.promise
      return Promise.resolve({
        has_more: false,
        limit: APP_PAGE_LIMIT,
        page: 1,
        total: 2,
        data: [makeConversation('conv-initial', 'Initial chat log')],
      })
    })

    render(<Logs appDetail={createAppDetailFixture({ id: 'app-search', mode: 'chat' })} />)
    expect(await screen.findByText('Initial chat log')).toBeInTheDocument()

    await runDebouncedUserInteraction(500, async (debouncedUser) => {
      await debouncedUser.type(
        screen.getByRole('searchbox', { name: 'common.operation.search' }),
        'alpha',
      )
    })

    await waitFor(() =>
      expect(getChatConversations).toHaveBeenCalledWith(
        expect.objectContaining({
          query: expect.objectContaining({ keyword: 'alpha' }),
        }),
      ),
    )
    expect(screen.getByText('Initial chat log')).toBeInTheDocument()
    expect(
      within(screen.getByRole('rowgroup', { busy: true })).getAllByRole('row', { hidden: true }),
    ).toHaveLength(1)

    await act(async () => {
      searchDeferred.resolve({
        has_more: false,
        limit: APP_PAGE_LIMIT,
        page: 1,
        total: 1,
        data: [makeConversation('conv-filtered', 'Alpha match log')],
      })
    })

    expect(await screen.findByText('Alpha match log')).toBeInTheDocument()
    expect(screen.queryByText('Initial chat log')).not.toBeInTheDocument()
  })

  it('waits for a keyword search that follows an empty result instead of showing the empty state', async () => {
    const searchDeferred = createDeferred<{
      has_more: boolean
      limit: number
      page: number
      total: number
      data: never[]
    }>()
    getChatConversations.mockImplementation((input?: { query?: { keyword?: string } }) => {
      if (input?.query?.keyword === 'alpha') return searchDeferred.promise
      return Promise.resolve({
        has_more: false,
        limit: APP_PAGE_LIMIT,
        page: 1,
        total: 0,
        data: [],
      })
    })

    render(<Logs appDetail={createAppDetailFixture({ id: 'app-empty-search', mode: 'chat' })} />)
    expect(await screen.findByText('appLog.table.empty.element.title')).toBeInTheDocument()

    await runDebouncedUserInteraction(500, async (debouncedUser) => {
      await debouncedUser.type(
        screen.getByRole('searchbox', { name: 'common.operation.search' }),
        'alpha',
      )
    })
    await waitFor(() =>
      expect(getChatConversations).toHaveBeenCalledWith(
        expect.objectContaining({ query: expect.objectContaining({ keyword: 'alpha' }) }),
      ),
    )
    expect(screen.queryByText('appLog.table.empty.element.title')).not.toBeInTheDocument()

    await act(async () => {
      searchDeferred.resolve({
        has_more: false,
        limit: APP_PAGE_LIMIT,
        page: 1,
        total: 0,
        data: [],
      })
    })
    expect(await screen.findByText('appLog.table.empty.element.title')).toBeInTheDocument()
  })

  it('does not retain previous app logs when switching to another appId', async () => {
    const user = userEvent.setup({ delay: null })
    getChatConversations.mockImplementation((input?: { params?: { app_id?: string } }) => {
      if (input?.params?.app_id === 'app-two') return new Promise(() => {})
      return Promise.resolve({
        has_more: false,
        limit: APP_PAGE_LIMIT,
        page: 1,
        total: 1,
        data: [
          {
            from_source: 'api',
            status: 'normal',
            summary: '',
            id: 'conv-app-1',
            name: 'App 1 private log',
            from_account_name: 'demo-user',
            read_at: null,
            message_count: 1,
            user_feedback_stats: { like: 0, dislike: 0 },
            admin_feedback_stats: { like: 0, dislike: 0 },
            updated_at: 1710000000,
            created_at: 1710000000,
            annotated: false,
          },
        ],
      })
    })

    function Harness() {
      const [appId, setAppId] = useState('app-one')
      return (
        <>
          <button type="button" onClick={() => setAppId('app-two')}>
            Switch app
          </button>
          <Logs appDetail={createAppDetailFixture({ id: appId, mode: 'chat' })} />
        </>
      )
    }

    render(<Harness />)
    expect(await screen.findByText('App 1 private log')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Switch app' }))

    await waitFor(() => expect(screen.queryByText('App 1 private log')).not.toBeInTheDocument())
    expect(screen.getByRole('rowgroup', { busy: true })).toBeInTheDocument()
  })
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.chatConversations.get': (input) => getChatConversations(input),
      'apps.byAppId.completionConversations.get': (input) => getCompletionConversations(input),
      'apps.byAppId.annotations.count.get': () => Promise.resolve({ count: 0 }),
    }),
  }
})
