// @vitest-environment node

import { ORPCError } from '@orpc/client'
import { QueryObserver, queryOptions } from '@tanstack/react-query'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { createDeferred } from '@/test/deferred'
import { createTestQueryClient } from '@/test/query-client'
import { prefetchQuery } from './prefetch-query'

const createClient = () => createTestQueryClient(undefined, { caches: createErrorToastCaches() })

/** A list whose request is refused once `refuse` is called. Toasts are deduplicated by query key. */
function createRefusedList(name: string) {
  const response = createDeferred<string[]>()
  const queryFn = () => response.promise
  const options = queryOptions({
    queryKey: ['list', name],
    queryFn,
    meta: { errorMessage: 'List failed' },
  })
  return { options, refuse: () => response.reject(new ORPCError('FORBIDDEN', { status: 403 })) }
}

describe('prefetchQuery failures', () => {
  beforeEach(() => {
    vi.spyOn(toast, 'error').mockReturnValue('toast')
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('stay silent while no component reads the query', async () => {
    const queryClient = createClient()
    const { options, refuse } = createRefusedList('unread')

    const request = prefetchQuery(queryClient, options)
    refuse()
    await request

    expect(queryClient.getQueryState(options.queryKey)?.status).toBe('error')
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('are reported for a component that joins the pending request', async () => {
    const queryClient = createClient()
    const { options, refuse } = createRefusedList('joined')

    const request = prefetchQuery(queryClient, options)
    const unsubscribe = new QueryObserver(queryClient, options).subscribe(() => {})
    refuse()
    await request

    expect(toast.error).toHaveBeenCalledExactlyOnceWith('List failed')
    unsubscribe()
  })

  it.each([
    { name: 'reports', errorToast: undefined, toasts: 1 },
    { name: 'silences', errorToast: false as const, toasts: 0 },
  ])(
    'follow a component on screen that $name them when its stale data is requested again',
    async ({ name, errorToast, toasts }) => {
      const queryClient = createClient()
      const { options, refuse } = createRefusedList(name)
      queryClient.setQueryData(options.queryKey, ['cached'])
      const unsubscribe = new QueryObserver(queryClient, {
        ...options,
        meta: { ...options.meta, errorToast },
      }).subscribe(() => {})

      const request = prefetchQuery(queryClient, { ...options, staleTime: 0 })
      expect(queryClient.isFetching(options)).toBe(1)
      refuse()
      await request

      expect(queryClient.getQueryState(options.queryKey)?.status).toBe('error')
      expect(toast.error).toHaveBeenCalledTimes(toasts)
      unsubscribe()
    },
  )
})
