import {
  defaultShouldDehydrateQuery,
  environmentManager,
  notifyManager,
  QueryClient,
} from '@tanstack/react-query'
import { createMutationInvalidation } from '@/service/console/mutation-invalidation'
import { createErrorToastCaches } from './query-error-toast'

const STALE_TIME = 1000 * 60 * 5

let hasConfiguredNotifyScheduler = false

function configureBrowserNotifyScheduler() {
  if (hasConfiguredNotifyScheduler || environmentManager.isServer()) return
  // TanStack Query v5 batches subscriber notifications with `setTimeout(..., 0)` (macrotask),
  // which can flash a frame of stale values when resetting forms or reading updated cache
  // immediately after a write. Switch to `queueMicrotask` to match TanStack Query v6's default,
  // while skipping tests to avoid `act()` warnings in suites that do not await every async
  // query state update.
  if (process.env.NODE_ENV === 'test') return
  notifyManager.setScheduler(queueMicrotask)
  hasConfiguredNotifyScheduler = true
}

function makeQueryClient() {
  // Request errors are reported once at the cache, not by the transport; the server has no toasts.
  const isServer = environmentManager.isServer()
  // A successful write refreshes its domain's queries in the background; the server has none.
  const invalidation = isServer ? undefined : createMutationInvalidation()
  const client = new QueryClient({
    ...(invalidation
      ? createErrorToastCaches({ onMutationSuccess: invalidation.onMutationSuccess })
      : {}),
    defaultOptions: {
      queries: {
        staleTime: STALE_TIME,
      },
      dehydrate: {
        shouldDehydrateQuery: (query) =>
          defaultShouldDehydrateQuery(query) || query.state.status === 'pending',
        shouldRedactErrors: () => false,
      },
    },
  })
  invalidation?.attach(client)
  return client
}

let browserQueryClient: QueryClient | undefined

export function getQueryClient() {
  if (environmentManager.isServer()) return makeQueryClient()
  if (!browserQueryClient) {
    configureBrowserNotifyScheduler()
    browserQueryClient = makeQueryClient()
  }
  return browserQueryClient
}
