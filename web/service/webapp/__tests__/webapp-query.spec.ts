// @vitest-environment node

import type {
  ConsumerAppsResponse,
  ConsumerConnectionProvidersResponse,
  WebAccountProfileResponse,
} from '@dify/contracts/api/web/types.gen'
import type { QueryKey } from '@tanstack/react-query'
import {
  CancelledError,
  InfiniteQueryObserver,
  MutationObserver,
  QueryClient,
  QueryObserver,
} from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { createDeferred } from '@/test/deferred'
import { webAppQuery } from '../index'
import { isWebAppQueryKey } from '../webapp-query'

const clients: QueryClient[] = []
const unsubscribers: Array<() => void> = []

function createQueryClient() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  clients.push(client)
  return client
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0))

const profile: WebAccountProfileResponse = {
  name: 'Joel',
  email: 'joel@example.com',
  avatar: null,
  avatar_url: null,
  is_password_set: true,
  interface_language: 'en-US',
  interface_theme: 'light',
  timezone: 'UTC',
}

const appsPage: ConsumerAppsResponse = {
  data: [],
  has_more: false,
  next_cursor: null,
}

const connectionsPage: ConsumerConnectionProvidersResponse = {
  data: [],
  has_more: false,
  next_cursor: null,
}

afterEach(() => {
  for (const unsubscribe of unsubscribers.splice(0)) unsubscribe()
  for (const client of clients.splice(0)) client.clear()
  vi.restoreAllMocks()
})

describe('webAppQuery mutation policy composition', () => {
  it.each([
    {
      name: 'account.profile.patch',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.account.profile.patch.mutationOptions({
            mutationFn: async () => profile,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({ body: { name: 'Ada' } }),
      affectedKeys: () => [
        webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
    {
      name: 'account.changeEmail.reset.post',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.account.changeEmail.reset.post.mutationOptions({
            mutationFn: async () => profile,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({ body: { new_email: 'ada@example.com', token: 'verified-token' } }),
      affectedKeys: () => [
        webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.me.connections.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
    {
      name: 'account.password.post',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.account.password.post.mutationOptions({
            mutationFn: async () => profile,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({
          body: {
            password: 'old-password',
            new_password: 'new-password',
            repeat_new_password: 'new-password',
          },
        }),
      affectedKeys: () => [
        webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
    {
      name: 'me.apps.byAppId.favorite.put',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.me.apps.byAppId.favorite.put.mutationOptions({
            mutationFn: async () => undefined,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({ params: { app_id: 'app-1' } }),
      affectedKeys: () => [
        webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.me.connections.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
    {
      name: 'me.apps.byAppId.favorite.delete',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.me.apps.byAppId.favorite.delete.mutationOptions({
            mutationFn: async () => undefined,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({ params: { app_id: 'app-1' } }),
      affectedKeys: () => [
        webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
    {
      name: 'me.apps.byAppId.delete',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.me.apps.byAppId.delete.mutationOptions({
            mutationFn: async () => undefined,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({ params: { app_id: 'app-1' } }),
      affectedKeys: () => [
        webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
    {
      name: 'me.connections.byConnectionKey.delete',
      run: (client: QueryClient, onSuccess: () => void) =>
        new MutationObserver(
          client,
          webAppQuery.me.connections.byConnectionKey.delete.mutationOptions({
            mutationFn: async () => undefined,
            meta: { errorToast: false },
            onSuccess,
          }),
        ).mutate({ params: { connection_key: 'conn-1' } }),
      affectedKeys: () => [
        webAppQuery.me.connections.get.queryOptions({ context: { authSession: 1 } }).queryKey,
        webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
      unaffectedKeys: () => [
        webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }).queryKey,
      ],
    },
  ])(
    '$name runs default invalidation alongside call-site onSuccess and keeps meta',
    async ({ run, affectedKeys, unaffectedKeys }) => {
      const client = createQueryClient()
      const keys: QueryKey[] = [...affectedKeys(), ...unaffectedKeys()]
      for (const key of keys) client.setQueryData(key, {})
      const callerOnSuccess = vi.fn()

      await run(client, callerOnSuccess)

      expect(callerOnSuccess).toHaveBeenCalledOnce()
      for (const key of affectedKeys()) expect(client.getQueryState(key)?.isInvalidated).toBe(true)
      for (const key of unaffectedKeys())
        expect(client.getQueryState(key)?.isInvalidated).toBe(false)
    },
  )

  it('starts caller feedback immediately while keeping the mutation pending until policy invalidation settles', async () => {
    const client = createQueryClient()
    const refetch = createDeferred<WebAccountProfileResponse>()
    const queryFn = vi
      .fn<() => Promise<WebAccountProfileResponse>>()
      .mockResolvedValueOnce(profile)
      .mockReturnValueOnce(refetch.promise)
    const profileOptions = webAppQuery.account.profile.get.queryOptions({
      context: { authSession: 1 },
    })
    const queryObserver = new QueryObserver(client, {
      ...profileOptions,
      queryFn,
    })
    unsubscribers.push(queryObserver.subscribe(() => undefined))
    await vi.waitFor(() => expect(queryObserver.getCurrentResult().isSuccess).toBe(true))

    const events: string[] = []
    const mutationOptions = webAppQuery.account.profile.patch.mutationOptions({
      mutationFn: async () => ({ ...profile, name: 'Ada' }),
      meta: { errorToast: false },
      onSuccess: () => {
        events.push('caller:onSuccess')
      },
      onSettled: () => {
        events.push('caller:onSettled')
      },
    })
    expect(mutationOptions.meta).toEqual({ errorToast: false })

    const mutationObserver = new MutationObserver(client, mutationOptions)
    let settled = false
    const mutating = mutationObserver.mutate({ body: { name: 'Ada' } }).then(() => {
      settled = true
    })
    await settle()

    expect(events).toEqual(['caller:onSuccess'])
    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(settled).toBe(false)
    expect(mutationObserver.getCurrentResult().status).toBe('pending')

    refetch.resolve({ ...profile, name: 'Ada' })
    await mutating

    expect(settled).toBe(true)
    expect(events).toEqual(['caller:onSuccess', 'caller:onSettled'])
    expect(queryObserver.getCurrentResult().data?.name).toBe('Ada')
  })
})

describe('webAppQuery invalidation and first-load cancellation', () => {
  it('cancels an in-flight first load and restarts with a post-write request', async () => {
    const client = createQueryClient()
    const responses: Array<ReturnType<typeof createDeferred<WebAccountProfileResponse>>> = []
    const queryFn = vi.fn(() => {
      const response = createDeferred<WebAccountProfileResponse>()
      responses.push(response)
      return response.promise
    })
    const observer = new QueryObserver(client, {
      ...webAppQuery.account.profile.get.queryOptions({ context: { authSession: 1 } }),
      queryFn,
    })
    unsubscribers.push(observer.subscribe(() => undefined))
    expect(queryFn).toHaveBeenCalledTimes(1)

    const mutation = new MutationObserver(
      client,
      webAppQuery.account.profile.patch.mutationOptions({
        mutationFn: async () => ({ ...profile, name: 'After Write' }),
        onSuccess: vi.fn(),
      }),
    )
    const mutating = mutation.mutate({ body: { name: 'After Write' } })
    await settle()

    expect(queryFn).toHaveBeenCalledTimes(2)

    // Even when the pre-write first load resolves last, the post-write response wins.
    responses[1]!.resolve({ ...profile, name: 'After Write' })
    responses[0]!.resolve({ ...profile, name: 'Before Write' })
    await mutating
    await settle()

    expect(observer.getCurrentResult().data?.name).toBe('After Write')
  })

  it('cancels an unobserved in-flight read during disconnect invalidation', async () => {
    const client = createQueryClient()
    const inFlight = createDeferred<ConsumerAppsResponse>()
    const queryFn = vi.fn().mockReturnValueOnce(inFlight.promise).mockResolvedValue(appsPage)
    const appsOptions = webAppQuery.me.apps.get.queryOptions({ context: { authSession: 1 } })
    const initialRead = client.query({ ...appsOptions, queryFn }).catch((error: unknown) => {
      return error
    })
    await settle()
    expect(queryFn).toHaveBeenCalledTimes(1)

    await new MutationObserver(
      client,
      webAppQuery.me.connections.byConnectionKey.delete.mutationOptions({
        mutationFn: async () => undefined,
      }),
    ).mutate({ params: { connection_key: 'conn-1' } })

    const readResult = await initialRead
    inFlight.resolve(appsPage)
    await settle()

    expect(readResult).toBeInstanceOf(CancelledError)
    expect(client.getQueryData(appsOptions.queryKey)).toBeUndefined()
    expect(client.getQueryState(appsOptions.queryKey)?.isInvalidated).toBe(true)
  })

  it('restarts an observed infinite query without dropping loaded pages while refetching', async () => {
    const client = createQueryClient()
    const firstPage = createDeferred<ConsumerConnectionProvidersResponse>()
    const refreshedPage = createDeferred<ConsumerConnectionProvidersResponse>()
    const provider = {
      provider: 'langgenius/github/github',
      label: { en_US: 'GitHub' },
      description: { en_US: 'Code hosting' },
      icon: null,
      icon_dark: null,
      connections_count: 1,
    }
    const queryFn = vi
      .fn()
      .mockReturnValueOnce(firstPage.promise)
      .mockReturnValueOnce(refreshedPage.promise)
    const observer = new InfiniteQueryObserver(client, {
      ...webAppQuery.me.connections.get.infiniteOptions({
        input: (cursor: string | undefined) => ({ query: { limit: 100, cursor } }),
        initialPageParam: undefined as string | undefined,
        getNextPageParam: () => undefined,
        context: { authSession: 1 },
      }),
      queryFn,
    })
    const seenData: Array<unknown> = []
    unsubscribers.push(observer.subscribe((result) => seenData.push(result.data)))

    firstPage.resolve({ ...connectionsPage, data: [provider] })
    await vi.waitFor(() => expect(observer.getCurrentResult().isSuccess).toBe(true))
    seenData.length = 0

    const disconnecting = new MutationObserver(
      client,
      webAppQuery.me.connections.byConnectionKey.delete.mutationOptions({
        mutationFn: async () => undefined,
      }),
    ).mutate({ params: { connection_key: 'conn-1' } })
    await settle()

    expect(queryFn).toHaveBeenCalledTimes(2)
    expect(seenData.every((data) => data !== undefined)).toBe(true)

    refreshedPage.resolve(connectionsPage)
    await disconnecting
    expect(observer.getCurrentResult().data?.pages[0]?.data).toEqual([])
  })
})

describe('webAppQuery scoped queryKey generation and prefix invalidation', () => {
  it('scopes queryOptions and infiniteOptions from context without breaking prefix invalidation', async () => {
    const client = createQueryClient()
    const address = { kind: 'default', code: 'shared-code' } as const

    const session1Profile = webAppQuery.account.profile.get.queryOptions({
      context: { authSession: 1 },
    })
    const session2Profile = webAppQuery.account.profile.get.queryOptions({
      context: { authSession: 2 },
    })
    const session1Apps = webAppQuery.me.apps.get.infiniteOptions({
      input: (cursor: string | undefined) => ({ query: { view: 'recent', cursor, limit: 100 } }),
      initialPageParam: undefined as string | undefined,
      getNextPageParam: () => undefined,
      context: { authSession: 1 },
    })
    const session2Apps = webAppQuery.me.apps.get.infiniteOptions({
      input: (cursor: string | undefined) => ({ query: { view: 'recent', cursor, limit: 100 } }),
      initialPageParam: undefined as string | undefined,
      getNextPageParam: () => undefined,
      context: { authSession: 2 },
    })
    const appParams = webAppQuery.parameters.get.queryOptions({
      context: { address, authSession: 1 },
    })
    const explicitKey = ['custom', 'profile', 99] as const
    const explicitProfile = webAppQuery.account.profile.get.queryOptions({
      queryKey: explicitKey,
      context: { authSession: 1 },
    })
    const unscopedFeatures = webAppQuery.systemFeatures.get.queryOptions()

    expect(session1Profile.queryKey).toEqual([...webAppQuery.account.profile.get.queryKey(), 1])
    expect(session2Profile.queryKey).toEqual([...webAppQuery.account.profile.get.queryKey(), 2])
    expect(session1Apps.queryKey).toEqual([
      ...webAppQuery.me.apps.get.key({
        type: 'infinite',
        input: { query: { view: 'recent', cursor: undefined, limit: 100 } },
      }),
      1,
    ])
    expect(session2Apps.queryKey).toEqual([
      ...webAppQuery.me.apps.get.key({
        type: 'infinite',
        input: { query: { view: 'recent', cursor: undefined, limit: 100 } },
      }),
      2,
    ])
    expect(appParams.queryKey).toEqual([...webAppQuery.parameters.get.queryKey(), address, 1])
    expect(explicitProfile.queryKey).toBe(explicitKey)
    expect(unscopedFeatures.queryKey).toEqual(webAppQuery.systemFeatures.get.queryKey())

    client.setQueryData(session1Profile.queryKey, profile)
    client.setQueryData(session2Profile.queryKey, profile)
    client.setQueryData(session1Apps.queryKey, { pages: [appsPage], pageParams: [undefined] })
    client.setQueryData(session2Apps.queryKey, { pages: [appsPage], pageParams: [undefined] })
    client.setQueryData(unscopedFeatures.queryKey, {
      ...createSystemFeaturesFixture(),
      console_web_url: '',
    })

    await new MutationObserver(
      client,
      webAppQuery.account.profile.patch.mutationOptions({ mutationFn: async () => profile }),
    ).mutate({ body: { name: 'Updated' } })

    expect(client.getQueryState(session1Profile.queryKey)?.isInvalidated).toBe(true)
    expect(client.getQueryState(session2Profile.queryKey)?.isInvalidated).toBe(true)
    expect(client.getQueryState(session1Apps.queryKey)?.isInvalidated).toBe(false)
    expect(client.getQueryState(unscopedFeatures.queryKey)?.isInvalidated).toBe(false)

    await new MutationObserver(
      client,
      webAppQuery.me.apps.byAppId.delete.mutationOptions({ mutationFn: async () => undefined }),
    ).mutate({ params: { app_id: 'app-1' } })

    expect(client.getQueryState(session1Apps.queryKey)?.isInvalidated).toBe(true)
    expect(client.getQueryState(session2Apps.queryKey)?.isInvalidated).toBe(true)
    expect(client.getQueryState(unscopedFeatures.queryKey)?.isInvalidated).toBe(false)
  })

  it('recognizes both legacy and generated webAppQuery keys without matching console or marketplace keys', () => {
    expect(isWebAppQueryKey(['webapp', 'conversations'])).toBe(true)
    expect(isWebAppQueryKey(webAppQuery.site.get.queryOptions().queryKey)).toBe(true)
    expect(
      isWebAppQueryKey(
        webAppQuery.me.apps.get.infiniteOptions({
          input: () => ({ query: { view: 'recent', limit: 100 } }),
          initialPageParam: undefined as string | undefined,
          getNextPageParam: () => undefined,
        }).queryKey,
      ),
    ).toBe(true)

    expect(isWebAppQueryKey([['console', 'systemFeatures', 'get'], { type: 'query' }])).toBe(false)
    expect(isWebAppQueryKey([['marketplace', 'pluginDetail'], { type: 'query' }])).toBe(false)
    expect(isWebAppQueryKey(['console', 'account', 'profile'])).toBe(false)
    expect(isWebAppQueryKey([])).toBe(false)
  })
})
