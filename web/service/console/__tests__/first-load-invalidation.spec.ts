// @vitest-environment node

import type { MutationFunctionContext, QueryKey } from '@tanstack/react-query'
import { MutationCache, MutationObserver, QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { createDeferred } from '@/test/deferred'
import { createMutationInvalidation } from '../mutation-invalidation'

type List = { data: string[] }

const clients: QueryClient[] = []
const unsubscribers: Array<() => void> = []

afterEach(() => {
  for (const unsubscribe of unsubscribers.splice(0)) unsubscribe()
  for (const client of clients.splice(0)) client.clear()
  vi.restoreAllMocks()
})

const annotationCountKey = (): QueryKey =>
  consoleQuery.apps.byAppId.annotations.count.get.queryKey({
    input: { params: { app_id: 'app-1' } },
  })

const annotationListKey = (): QueryKey =>
  consoleQuery.apps.byAppId.annotations.get.queryKey({
    input: { params: { app_id: 'app-1' }, query: { page: 1, limit: 10 } },
  })

/**
 * Mounts a list whose responses resolve only when the test says so, in the
 * order the test chooses.
 */
function mountList(queryKey: QueryKey, { withFallback = false } = {}) {
  const invalidation = createMutationInvalidation()
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
    ...(withFallback && {
      mutationCache: new MutationCache({
        onSuccess: (_data, _variables, _result, mutation) =>
          invalidation.onMutationSuccess(mutation),
      }),
    }),
  })
  clients.push(client)
  if (withFallback) unsubscribers.push(invalidation.attach(client))
  const responses: Array<ReturnType<typeof createDeferred<List>>> = []
  const queryFn = vi.fn(() => {
    const response = createDeferred<List>()
    responses.push(response)
    return response.promise
  })
  const observer = new QueryObserver<List>(client, { queryKey, queryFn })
  unsubscribers.push(observer.subscribe(() => undefined))
  const context: MutationFunctionContext = { client, meta: undefined }
  return { client, observer, queryFn, responses, context }
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0))

describe('invalidation during a first load', () => {
  it('reproduces the race: invalidateQueries alone keeps the response read before the write', async () => {
    const { client, observer, queryFn, responses } = mountList(annotationListKey())
    expect(queryFn).toHaveBeenCalledTimes(1)

    const invalidation = client.invalidateQueries({ queryKey: annotationListKey() })
    responses[0]!.resolve({ data: ['before write'] })
    await invalidation

    // The invalidation joined the in-flight first load instead of starting a new one.
    expect(queryFn).toHaveBeenCalledTimes(1)
    expect(observer.getCurrentResult().data).toEqual({ data: ['before write'] })
    expect(client.getQueryState(annotationListKey())?.isInvalidated).toBe(false)
  })

  it('restarts the first load so the list shows the write', async () => {
    const { observer, queryFn, responses, client } = mountList(annotationListKey())

    const invalidation = invalidateQueryKeys(client, [annotationListKey()])
    await settle()
    expect(queryFn).toHaveBeenCalledTimes(2)

    // The pre-write response arrives last and must not win.
    responses[1]!.resolve({ data: ['after write'] })
    responses[0]!.resolve({ data: ['before write'] })
    await invalidation
    await settle()

    expect(observer.getCurrentResult().data).toEqual({ data: ['after write'] })
  })

  it('gives a caller awaiting the first load the read that replaces it', async () => {
    const { client, queryFn, responses } = mountList(annotationListKey())
    const awaited = client.query({ queryKey: annotationListKey(), queryFn })

    const invalidation = invalidateQueryKeys(client, [annotationListKey()])
    await settle()
    responses[1]!.resolve({ data: ['after write'] })
    await invalidation

    await expect(awaited).resolves.toEqual({ data: ['after write'] })
    expect(queryFn).toHaveBeenCalledTimes(2)
  })

  it('keeps showing loaded data while a refetch restarts, without reverting', async () => {
    const { observer, queryFn, responses, client } = mountList(annotationListKey())
    responses[0]!.resolve({ data: ['loaded'] })
    await settle()
    const seen: Array<List | undefined> = []
    unsubscribers.push(observer.subscribe((result) => seen.push(result.data)))

    const invalidation = invalidateQueryKeys(client, [annotationListKey()])
    await settle()
    responses[1]!.resolve({ data: ['after write'] })
    await invalidation
    await settle()

    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(seen.every((data) => data !== undefined)).toBe(true)
    expect(observer.getCurrentResult().data).toEqual({ data: ['after write'] })
  })

  it('scopes first-load cancellation and invalidation to exact matches when exact is true', async () => {
    const exactKey = consoleQuery.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'app-1' } },
    })
    const prefixKey: QueryKey = exactKey.slice(0, -1)
    const { observer, queryFn, responses, client } = mountList(prefixKey)
    const childResponses: Array<ReturnType<typeof createDeferred<List>>> = []
    const childFn = vi.fn(() => {
      const response = createDeferred<List>()
      childResponses.push(response)
      return response.promise
    })
    const childObserver = new QueryObserver<List>(client, { queryKey: exactKey, queryFn: childFn })
    unsubscribers.push(childObserver.subscribe(() => undefined))
    await settle()

    const invalidation = invalidateQueryKeys(client, [prefixKey], { exact: true })
    await settle()
    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(childFn).toHaveBeenCalledTimes(1)

    responses[1]!.resolve({ data: ['prefix after write'] })
    responses[0]!.resolve({ data: ['prefix before write'] })
    childResponses[0]!.resolve({ data: ['child initial'] })
    await invalidation
    await settle()

    expect(observer.getCurrentResult().data).toEqual({ data: ['prefix after write'] })
    expect(childObserver.getCurrentResult().data).toEqual({ data: ['child initial'] })
    expect(client.getQueryState(exactKey)?.isInvalidated).toBe(false)
  })

  it('marks queries stale without cancelling an in-flight first load when refetchType is none', async () => {
    const { observer, queryFn, responses, client } = mountList(annotationListKey())
    const cancelSpy = vi.spyOn(client, 'cancelQueries')

    await invalidateQueryKeys(client, [annotationListKey()], { refetchType: 'none' })

    expect(cancelSpy).not.toHaveBeenCalled()
    expect(queryFn).toHaveBeenCalledTimes(1)
    expect(client.getQueryState(annotationListKey())?.isInvalidated).toBe(true)

    responses[0]!.resolve({ data: ['first load'] })
    await settle()
    expect(observer.getCurrentResult().data).toEqual({ data: ['first load'] })
  })

  it('preserves an in-flight first load without cancelling when cancelRefetch is false', async () => {
    const { observer, queryFn, responses, client } = mountList(annotationListKey())
    const cancelSpy = vi.spyOn(client, 'cancelQueries')

    const invalidation = invalidateQueryKeys(client, [annotationListKey()], {
      cancelRefetch: false,
    })

    expect(cancelSpy).not.toHaveBeenCalled()
    expect(queryFn).toHaveBeenCalledTimes(1)
    expect(client.getQueryState(annotationListKey())?.isInvalidated).toBe(true)

    responses[0]!.resolve({ data: ['first load'] })
    await invalidation
    await settle()
    expect(observer.getCurrentResult().data).toEqual({ data: ['first load'] })
  })

  it('scopes first-load cancellation and invalidation with predicate', async () => {
    const matchingKey = consoleQuery.apps.byAppId.annotations.get.queryKey({
      input: { params: { app_id: 'app-1' }, query: { page: 1, limit: 10 } },
    })
    const otherKey = consoleQuery.apps.byAppId.annotations.get.queryKey({
      input: { params: { app_id: 'app-2' }, query: { page: 1, limit: 10 } },
    })
    const prefixKey = consoleQuery.apps.byAppId.annotations.get.key()
    const { observer, queryFn, responses, client } = mountList(matchingKey)
    const otherResponses: Array<ReturnType<typeof createDeferred<List>>> = []
    const otherFn = vi.fn(() => {
      const response = createDeferred<List>()
      otherResponses.push(response)
      return response.promise
    })
    const otherObserver = new QueryObserver<List>(client, { queryKey: otherKey, queryFn: otherFn })
    unsubscribers.push(otherObserver.subscribe(() => undefined))
    await settle()

    const invalidation = invalidateQueryKeys(client, [prefixKey], {
      predicate: (query) =>
        (query.queryKey[1] as { input?: { params?: { app_id?: string } } } | undefined)?.input
          ?.params?.app_id === 'app-1',
    })
    await settle()
    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(otherFn).toHaveBeenCalledTimes(1)

    responses[1]!.resolve({ data: ['app-1 after write'] })
    responses[0]!.resolve({ data: ['app-1 before write'] })
    otherResponses[0]!.resolve({ data: ['app-2 initial'] })
    await invalidation
    await settle()

    expect(observer.getCurrentResult().data).toEqual({ data: ['app-1 after write'] })
    expect(otherObserver.getCurrentResult().data).toEqual({ data: ['app-2 initial'] })
    expect(client.getQueryState(otherKey)?.isInvalidated).toBe(false)
  })

  it('forwards throwOnError to invalidateQueries when a refetch rejects', async () => {
    const failure = new Error('refresh failed')
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    clients.push(client)
    const queryKey = annotationListKey()
    client.setQueryData(queryKey, { data: ['initial'] })
    const observer = new QueryObserver<List>(client, {
      queryKey,
      queryFn: vi.fn().mockRejectedValue(failure),
      staleTime: Infinity,
    })
    unsubscribers.push(observer.subscribe(() => undefined))

    await expect(invalidateQueryKeys(client, [queryKey], { throwOnError: true })).rejects.toBe(
      failure,
    )
  })
})

describe('annotation policies', () => {
  const params = { app_id: 'app-1' }

  it.each([
    ['create', () => consoleQuery.apps.byAppId.annotations.post.mutationOptions()],
    ['edit', () => consoleQuery.apps.byAppId.annotations.byAnnotationId.post.mutationOptions()],
    ['delete', () => consoleQuery.apps.byAppId.annotations.byAnnotationId.delete.mutationOptions()],
    ['batch delete', () => consoleQuery.apps.byAppId.annotations.delete.mutationOptions()],
  ])(
    '%s refreshes a list still on its first load with a post-write request',
    async (_, options) => {
      const { observer, queryFn, responses, context } = mountList(annotationListKey())
      const { onSettled } = options()

      const refresh = Promise.resolve(
        (onSettled as (...args: unknown[]) => unknown)(
          undefined,
          null,
          { params: { ...params, annotation_id: 'annotation-1' } },
          undefined,
          context,
        ),
      )
      await settle()
      responses[1]!.resolve({ data: ['after write'] })
      responses[0]!.resolve({ data: ['before write'] })
      await refresh
      await settle()

      expect(queryFn).toHaveBeenCalledTimes(2)
      expect(observer.getCurrentResult().data).toEqual({ data: ['after write'] })
    },
  )

  it.each([
    ['create', () => consoleQuery.apps.byAppId.annotations.post.mutationOptions()],
    ['delete', () => consoleQuery.apps.byAppId.annotations.byAnnotationId.delete.mutationOptions()],
    ['batch delete', () => consoleQuery.apps.byAppId.annotations.delete.mutationOptions()],
  ])('%s leaves the annotation quota to the fallback', async (_, options) => {
    const client = new QueryClient()
    clients.push(client)
    const invalidated = vi.spyOn(client, 'invalidateQueries')
    const { onSettled } = options()

    await (onSettled as (...args: unknown[]) => unknown)(
      undefined,
      null,
      { params: { ...params, annotation_id: 'annotation-1' } },
      undefined,
      { client, meta: undefined },
    )

    expect(invalidated.mock.calls.map(([filters]) => filters?.queryKey)).not.toContainEqual(
      consoleQuery.features.get.key(),
    )
    expect(options().meta?.alsoInvalidate).toEqual(['features'])
  })

  it('does not refresh after a failed write', async () => {
    const client = new QueryClient()
    clients.push(client)
    const invalidated = vi.spyOn(client, 'invalidateQueries')
    const { onSettled } = consoleQuery.apps.byAppId.annotations.delete.mutationOptions()

    await (onSettled as (...args: unknown[]) => unknown)(
      undefined,
      new Error('failed'),
      { params },
      undefined,
      { client, meta: undefined },
    )

    expect(invalidated).not.toHaveBeenCalled()
  })

  // Export stays disabled while the count reads 0, so the count must not keep a
  // pre-write first load either.
  it('restarts a first load of the annotation count after an add', async () => {
    const { observer, queryFn, responses, context } = mountList(annotationCountKey())
    const { onSettled } = consoleQuery.apps.byAppId.annotations.post.mutationOptions()

    ;(onSettled as (...args: unknown[]) => unknown)(undefined, null, { params }, undefined, context)
    await settle()
    responses[1]!.resolve({ data: ['1 annotation'] })
    responses[0]!.resolve({ data: ['0 annotations'] })
    await settle()

    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(observer.getCurrentResult().data).toEqual({ data: ['1 annotation'] })
  })

  it('waits for the annotation list on an add but not for the quota', async () => {
    const { client, queryFn, responses } = mountList(annotationListKey(), { withFallback: true })
    responses[0]!.resolve({ data: ['loaded'] })
    await settle()
    const quotaLoad = createDeferred<unknown>()
    const quotaFn = vi.fn().mockReturnValueOnce(quotaLoad.promise).mockResolvedValue({})
    const quota = new QueryObserver(client, {
      queryKey: consoleQuery.features.get.queryKey(),
      queryFn: quotaFn,
    })
    unsubscribers.push(quota.subscribe(() => undefined))
    await settle()

    let added = false
    const mutation = new MutationObserver(
      client,
      consoleQuery.apps.byAppId.annotations.post.mutationOptions({
        mutationFn: async () => ({ id: 'annotation-1' }),
      }),
    )
    const adding = mutation.mutate({ params, body: { question: 'q', answer: 'a' } }).then(() => {
      added = true
    })
    await settle()
    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(added).toBe(false)

    // The list lands; the quota's first load is still pending and does not hold the add.
    responses[1]!.resolve({ data: ['after write'] })
    await adding
    expect(added).toBe(true)
    // That observed load started before the write: the fallback restarts it.
    await vi.waitFor(() => expect(quotaFn).toHaveBeenCalledTimes(2))
    quotaLoad.resolve({})
    await vi.waitFor(() => expect(quota.getCurrentResult().isSuccess).toBe(true))
  })
})
