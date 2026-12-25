import type { QueryClient } from '@tanstack/react-query'
import { ORPCError } from '@orpc/client'
import {
  infiniteQueryOptions,
  QueryClientProvider,
  queryOptions,
  skipToken,
} from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { setPreloadableRoutes } from '@/app/routes/preload'
import { createTestQueryClient } from '@/test/query-client'
import {
  DEFAULT_FOCUS_INTENT_DELAY_MS,
  DEFAULT_HOVER_INTENT_DELAY_MS,
  usePrefetchOnIntent,
} from './use-prefetch-on-intent'

function createFreshQueryClient(withErrorToast = false) {
  return createTestQueryClient(undefined, {
    caches: withErrorToast ? createErrorToastCaches() : undefined,
  })
}

function PrefetchTarget({
  href,
  enabled = true,
  hoverDelayMs,
  focusDelayMs,
  prefetchOnPointerDown,
  getQueries,
}: {
  href?: string
  enabled?: boolean
  hoverDelayMs?: number
  focusDelayMs?: number
  prefetchOnPointerDown?: boolean
  getQueries: Parameters<typeof usePrefetchOnIntent>[0]['getQueries']
}) {
  const handlers = usePrefetchOnIntent({
    href,
    enabled,
    hoverDelayMs,
    focusDelayMs,
    prefetchOnPointerDown,
    getQueries,
  })

  return (
    <div {...handlers} data-testid="row-container">
      <a href="/target" {...handlers}>
        Target link
      </a>
      <button type="button">Inner action</button>
    </div>
  )
}

function renderTarget(
  queryClient: QueryClient,
  props: React.ComponentProps<typeof PrefetchTarget>,
) {
  return render(
    <QueryClientProvider client={queryClient}>
      <PrefetchTarget {...props} />
    </QueryClientProvider>,
  )
}

describe('usePrefetchOnIntent', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('fires 0 requests when pointerEnter is cancelled by pointerLeave before the hover delay', () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-1' }))
    const options = queryOptions({ queryKey: ['item', '1'], queryFn })

    renderTarget(queryClient, {
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    fireEvent.pointerEnter(link)
    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS - 10)
    })
    fireEvent.pointerLeave(link)
    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS * 2)
    })

    expect(queryFn).not.toHaveBeenCalled()
    expect(queryClient.getQueryData(options.queryKey)).toBeUndefined()
  })

  it('fires 1 request and populates cache after sustained pointerEnter past the hover delay', async () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-1', name: 'Prefetched' }))
    const options = queryOptions({ queryKey: ['item', '1'], queryFn })

    renderTarget(queryClient, {
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    fireEvent.pointerEnter(link)
    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS - 1)
    })
    expect(queryFn).not.toHaveBeenCalled()

    await act(async () => {
      vi.advanceTimersByTime(1)
    })

    expect(queryFn).toHaveBeenCalledTimes(1)
    expect(queryClient.getQueryData(options.queryKey)).toEqual({
      id: 'item-1',
      name: 'Prefetched',
    })
  })

  it('downloads the page code of the link together with its queries', () => {
    const lazy = vi.fn(async () => ({}))
    setPreloadableRoutes([{ path: 'target', lazy }])
    onTestFinished(() => setPreloadableRoutes([]))
    renderTarget(createFreshQueryClient(), { href: '/target', getQueries: () => [] })

    fireEvent.pointerEnter(screen.getByRole('link', { name: 'Target link' }))
    expect(lazy).not.toHaveBeenCalled()
    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS)
    })

    expect(lazy).toHaveBeenCalledOnce()
  })

  it('fires 0 requests on rapid focus/blur and 1 request on sustained keyboard focus', async () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-1' }))
    const options = queryOptions({ queryKey: ['item', '1'], queryFn })

    renderTarget(queryClient, {
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    fireEvent.focus(link)
    act(() => {
      vi.advanceTimersByTime(DEFAULT_FOCUS_INTENT_DELAY_MS - 10)
    })
    fireEvent.blur(link, { relatedTarget: document.body })
    act(() => {
      vi.advanceTimersByTime(DEFAULT_FOCUS_INTENT_DELAY_MS * 2)
    })
    expect(queryFn).not.toHaveBeenCalled()

    fireEvent.focus(link)
    await act(async () => {
      vi.advanceTimersByTime(DEFAULT_FOCUS_INTENT_DELAY_MS)
    })
    expect(queryFn).toHaveBeenCalledTimes(1)
  })

  it('keeps pending focus intent when moving focus to a child inside the same container', async () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-row' }))
    const options = queryOptions({ queryKey: ['item', 'row'], queryFn })

    const RowContainer = ({ enabled = true }: { enabled?: boolean }) => {
      const handlers = usePrefetchOnIntent({
        enabled,
        getQueries: () => [options],
      })
      return (
        <div {...handlers} data-testid="row">
          <a href="/row">Row link</a>
          <button type="button">Row action</button>
        </div>
      )
    }

    render(
      <QueryClientProvider client={queryClient}>
        <RowContainer />
      </QueryClientProvider>,
    )

    const row = screen.getByTestId('row')
    const button = screen.getByRole('button', { name: 'Row action' })
    fireEvent.focus(row)
    fireEvent.blur(row, { relatedTarget: button })

    await act(async () => {
      vi.advanceTimersByTime(DEFAULT_FOCUS_INTENT_DELAY_MS)
    })

    expect(queryFn).toHaveBeenCalledTimes(1)
  })

  it('triggers 0 additional requests on repeated hovers while cached data is fresh within staleTime', async () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ count: 1 }))
    const options = queryOptions({
      queryKey: ['item', 'stale-check'],
      queryFn,
      staleTime: 5 * 60 * 1000,
    })

    renderTarget(queryClient, {
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })

    // First sustained hover populates cache.
    fireEvent.pointerEnter(link)
    await act(async () => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS)
    })
    fireEvent.pointerLeave(link)
    expect(queryFn).toHaveBeenCalledTimes(1)

    // Repeated hovers within staleTime trigger 0 network requests.
    for (let i = 0; i < 3; i += 1) {
      fireEvent.pointerEnter(link)
      await act(async () => {
        vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS)
      })
      fireEvent.pointerLeave(link)
    }
    expect(queryFn).toHaveBeenCalledTimes(1)

    // After staleTime expires, another sustained hover refreshes once.
    act(() => {
      vi.advanceTimersByTime(5 * 60 * 1000 + 1)
    })
    fireEvent.pointerEnter(link)
    await act(async () => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS)
    })
    expect(queryFn).toHaveBeenCalledTimes(2)
  })

  it('cancels pending timers on unmount and fires 0 requests', () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-1' }))
    const options = queryOptions({ queryKey: ['item', 'unmount'], queryFn })

    const view = renderTarget(queryClient, {
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    fireEvent.pointerEnter(link)
    fireEvent.focus(link)
    act(() => {
      vi.advanceTimersByTime(50)
    })

    view.unmount()

    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS * 2)
    })

    expect(queryFn).not.toHaveBeenCalled()
  })

  it('does not prefetch when disabled or when disabled before the timer fires', () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-1' }))
    const options = queryOptions({ queryKey: ['item', 'disabled'], queryFn })

    const view = renderTarget(queryClient, {
      enabled: false,
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    fireEvent.pointerEnter(link)
    fireEvent.focus(link)
    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS * 2)
    })
    expect(queryFn).not.toHaveBeenCalled()

    // Re-enable, start hover, then disable mid-delay.
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <PrefetchTarget enabled getQueries={() => [options]} />
      </QueryClientProvider>,
    )
    fireEvent.pointerEnter(link)
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <PrefetchTarget enabled={false} getQueries={() => [options]} />
      </QueryClientProvider>,
    )
    act(() => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS * 2)
    })
    expect(queryFn).not.toHaveBeenCalled()
  })

  it('swallows background query rejections silently and skips skipToken options', async () => {
    const toastErrorSpy = vi.spyOn(toast, 'error')
    const queryClient = createFreshQueryClient(true)
    const failingOptions = queryOptions({
      queryKey: ['item', 'failing'],
      queryFn: async (): Promise<unknown> => {
        throw new ORPCError('FORBIDDEN', { status: 403, message: 'Forbidden' })
      },
    })
    const skippedCondition = false
    const skippedOptions = queryOptions({
      queryKey: ['item', 'skipped'],
      queryFn: skippedCondition ? async () => ({ ok: true }) : skipToken,
    })

    renderTarget(queryClient, {
      focusDelayMs: 0,
      getQueries: () => [failingOptions, skippedOptions],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    await act(async () => {
      fireEvent.focus(link)
      await vi.runAllTimersAsync()
    })

    expect(queryClient.getQueryState(failingOptions.queryKey)?.status).toBe('error')
    expect(toastErrorSpy).not.toHaveBeenCalled()
    expect(queryClient.getQueryData(skippedOptions.queryKey)).toBeUndefined()
  })

  it('requests infinite queries with silent rejection handling and skipToken guard', async () => {
    const toastErrorSpy = vi.spyOn(toast, 'error')
    const queryClient = createFreshQueryClient(true)
    const infiniteFn = vi.fn(async ({ pageParam }: { pageParam: number }) => ({
      items: [`page-${pageParam}`],
      nextPage: undefined as number | undefined,
    }))
    const listOptions = infiniteQueryOptions({
      queryKey: ['items', 'infinite'],
      queryFn: infiniteFn,
      initialPageParam: 1,
      getNextPageParam: (lastPage) => lastPage.nextPage,
    })
    const failingInfiniteOptions = infiniteQueryOptions({
      queryKey: ['items', 'infinite-failing'],
      queryFn: async (): Promise<unknown> => {
        throw new ORPCError('FORBIDDEN', { status: 403, message: 'Forbidden' })
      },
      initialPageParam: 1,
      getNextPageParam: () => undefined,
    })
    const skippedCondition = false
    const skippedInfiniteOptions = infiniteQueryOptions({
      queryKey: ['items', 'infinite-skipped'],
      queryFn: skippedCondition ? async () => ({ items: [] as string[] }) : skipToken,
      initialPageParam: 1,
      getNextPageParam: () => undefined,
    })

    renderTarget(queryClient, {
      focusDelayMs: 0,
      getQueries: () => [listOptions, failingInfiniteOptions, skippedInfiniteOptions],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    await act(async () => {
      fireEvent.focus(link)
      await vi.runAllTimersAsync()
    })

    expect(queryClient.getQueryState(failingInfiniteOptions.queryKey)?.status).toBe('error')
    expect(infiniteFn).toHaveBeenCalledTimes(1)
    expect(queryClient.getQueryData(listOptions.queryKey)).toEqual({
      pageParams: [1],
      pages: [{ items: ['page-1'], nextPage: undefined }],
    })
    expect(toastErrorSpy).not.toHaveBeenCalled()
    expect(queryClient.getQueryData(skippedInfiniteOptions.queryKey)).toBeUndefined()
  })

  it('prefetches immediately on primary pointerDown only when enabled and ignores modified clicks', async () => {
    const queryClient = createFreshQueryClient()
    const queryFn = vi.fn(async () => ({ id: 'item-1' }))
    const options = queryOptions({
      queryKey: ['item', 'pointer-down'],
      queryFn,
      staleTime: 60_000,
    })

    // Disabled by default so card/row callers with inner buttons are unaffected.
    const defaultView = renderTarget(queryClient, {
      getQueries: () => [options],
    })
    fireEvent.pointerDown(screen.getByRole('link', { name: 'Target link' }), { button: 0 })
    expect(queryFn).not.toHaveBeenCalled()
    defaultView.unmount()

    renderTarget(queryClient, {
      prefetchOnPointerDown: true,
      getQueries: () => [options],
    })

    const link = screen.getByRole('link', { name: 'Target link' })
    fireEvent.pointerDown(link, { button: 2 })
    fireEvent.pointerDown(link, { button: 0, metaKey: true })
    fireEvent.pointerDown(link, { button: 0, ctrlKey: true })
    fireEvent.pointerDown(link, { button: 0, shiftKey: true })
    fireEvent.pointerDown(link, { button: 0, altKey: true })
    expect(queryFn).not.toHaveBeenCalled()

    // Pending hover timer is cancelled when primary pointerDown fires immediately.
    fireEvent.pointerEnter(link)
    await act(async () => {
      fireEvent.pointerDown(link, { button: 0 })
    })
    expect(queryFn).toHaveBeenCalledTimes(1)

    await act(async () => {
      vi.advanceTimersByTime(DEFAULT_HOVER_INTENT_DELAY_MS * 2)
    })
    expect(queryFn).toHaveBeenCalledTimes(1)
  })

  it.each([
    { status: 403, requests: 1 },
    { status: 404, requests: 1 },
    { status: 503, requests: 2 },
  ])(
    'sends $requests request(s) when the first answer is $status',
    async ({ status, requests }) => {
      const queryFn = vi
        .fn<() => Promise<unknown>>()
        .mockRejectedValueOnce(new ORPCError('FAILED', { status }))
        .mockResolvedValue({})
      const options = queryOptions({ queryKey: ['item', 'retry'], queryFn })
      renderTarget(createFreshQueryClient(), { focusDelayMs: 0, getQueries: () => [options] })

      await act(async () => {
        fireEvent.focus(screen.getByRole('link', { name: 'Target link' }))
        await vi.runAllTimersAsync()
      })

      expect(queryFn).toHaveBeenCalledTimes(requests)
    },
  )
})
