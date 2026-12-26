import { dehydrate, MutationObserver, QueryObserver } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'
import { getQueryClient } from '../get-query-client'

describe('getQueryClient', () => {
  it('preserves the default of no retries for imperative queries', async () => {
    const queryClient = getQueryClient()
    const queryKey = ['failed-imperative-query']
    const error = new Error('Unavailable')
    const queryFn = vi.fn().mockRejectedValue(error)

    await expect(queryClient.query({ queryKey, queryFn })).rejects.toBe(error)

    expect(queryFn).toHaveBeenCalledOnce()
    queryClient.removeQueries({ queryKey })
  })

  it('includes pending queries in dehydrated state', async () => {
    const queryClient = getQueryClient()
    const queryKey = ['pending-dehydration']
    let resolveQuery!: (value: string) => void
    const queryPromise = new Promise<string>((resolve) => {
      resolveQuery = resolve
    })
    const queryExecution = queryClient.query({
      queryKey,
      queryFn: () => queryPromise,
    })

    expect(dehydrate(queryClient).queries).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          queryKey,
          state: expect.objectContaining({ status: 'pending' }),
        }),
      ]),
    )

    resolveQuery('ready')
    await queryExecution
    queryClient.removeQueries({ queryKey })
  })

  it("refreshes the mutation's domain after a console write that no policy covers", async () => {
    const queryClient = getQueryClient()
    const queryKey = consoleQuery.apps.get.queryKey({ input: { query: { page: 1 } } })
    const queryFn = vi.fn(async () => queryFn.mock.calls.length)
    const query = new QueryObserver(queryClient, { queryKey, queryFn, staleTime: Infinity })
    const unsubscribe = query.subscribe(() => undefined)
    await vi.waitFor(() => expect(query.getCurrentResult().data).toBe(1))
    // Freshness is compared by timestamp: the write succeeds after the read.
    await new Promise((resolve) => setTimeout(resolve, 2))

    await new MutationObserver(queryClient, {
      mutationKey: consoleQuery.apps.byAppId.put.mutationKey(),
      mutationFn: async () => 'renamed',
    }).mutate(undefined)

    await vi.waitFor(() => expect(query.getCurrentResult().data).toBe(2))
    unsubscribe()
    queryClient.removeQueries({ queryKey })
  })
})

async function loadFreshQueryClientModule() {
  vi.resetModules()
  const reactQuery = await import('@tanstack/react-query')
  const { getQueryClient: getFreshQueryClient } = await import('../get-query-client')
  return { ...reactQuery, getQueryClient: getFreshQueryClient }
}

describe('getQueryClient notifyManager scheduler', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.restoreAllMocks()
    vi.resetModules()
  })

  it('keeps the default macrotask scheduler in test environments', async () => {
    const {
      defaultScheduler,
      getQueryClient: getFreshQueryClient,
      notifyManager,
      QueryObserver: FreshQueryObserver,
    } = await loadFreshQueryClientModule()
    onTestFinished(() => notifyManager.setScheduler(defaultScheduler))
    const setScheduler = vi.spyOn(notifyManager, 'setScheduler')

    const queryClient = getFreshQueryClient()
    expect(setScheduler).not.toHaveBeenCalled()

    const queryKey = ['scheduler-test-env']
    const onUpdate = vi.fn()
    const observer = new FreshQueryObserver(queryClient, { queryKey, enabled: false })
    const unsubscribe = observer.subscribe(notifyManager.batchCalls(onUpdate))

    queryClient.setQueryData(queryKey, 'updated')
    await Promise.resolve()
    expect(onUpdate).not.toHaveBeenCalled()

    await vi.waitFor(() => expect(onUpdate).toHaveBeenCalledOnce())
    expect(observer.getCurrentResult().data).toBe('updated')
    unsubscribe()
    queryClient.removeQueries({ queryKey })
  })

  it.each(['development', 'production'])(
    'configures queueMicrotask once in non-test browser environments (%s)',
    async (nodeEnv) => {
      vi.stubEnv('NODE_ENV', nodeEnv)
      const {
        defaultScheduler,
        getQueryClient: getFreshQueryClient,
        notifyManager,
        QueryObserver: FreshQueryObserver,
      } = await loadFreshQueryClientModule()
      onTestFinished(() => notifyManager.setScheduler(defaultScheduler))
      const setScheduler = vi.spyOn(notifyManager, 'setScheduler')

      const firstClient = getFreshQueryClient()
      const secondClient = getFreshQueryClient()

      expect(secondClient).toBe(firstClient)
      expect(setScheduler).toHaveBeenCalledExactlyOnceWith(queueMicrotask)

      const queryKey = ['scheduler-microtask', nodeEnv]
      const onUpdate = vi.fn()
      const observer = new FreshQueryObserver(firstClient, { queryKey, enabled: false })
      const unsubscribe = observer.subscribe(notifyManager.batchCalls(onUpdate))

      firstClient.setQueryData(queryKey, 'updated')
      expect(onUpdate).not.toHaveBeenCalled()

      await Promise.resolve()
      expect(onUpdate).toHaveBeenCalledOnce()
      expect(observer.getCurrentResult().data).toBe('updated')
      unsubscribe()
      firstClient.removeQueries({ queryKey })
    },
  )

  it('does not configure the browser scheduler on the server', async () => {
    vi.stubEnv('NODE_ENV', 'production')
    const {
      defaultScheduler,
      environmentManager,
      getQueryClient: getFreshQueryClient,
      notifyManager,
    } = await loadFreshQueryClientModule()
    onTestFinished(() => notifyManager.setScheduler(defaultScheduler))
    vi.spyOn(environmentManager, 'isServer').mockReturnValue(true)
    const setScheduler = vi.spyOn(notifyManager, 'setScheduler')

    const firstClient = getFreshQueryClient()
    const secondClient = getFreshQueryClient()

    expect(secondClient).not.toBe(firstClient)
    expect(setScheduler).not.toHaveBeenCalled()
  })
})
