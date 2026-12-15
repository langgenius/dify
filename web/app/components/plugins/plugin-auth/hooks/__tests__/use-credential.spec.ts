import type { PluginPayload } from '../../types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { AuthCategory, CredentialTypeEnum } from '../../types'
import {
  useAddPluginCredentialHook,
  useDeletePluginCredentialHook,
  useDeletePluginOAuthCustomClientHook,
  useGetPluginCredentialInfoHook,
  useGetPluginCredentialSchemaHook,
  useGetPluginOAuthClientSchemaHook,
  useGetPluginOAuthUrlHook,
  useInvalidPluginCredentialInfoHook,
  useSetPluginDefaultCredentialHook,
  useSetPluginOAuthCustomClientHook,
  useUpdatePluginCredentialHook,
} from '../use-credential'

const mockRequest = vi.hoisted(() => vi.fn<typeof import('@/service/base').request>())
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: (...args: Parameters<typeof import('@/service/base').request>) => mockRequest(...args),
}))

const toolPayload = {
  category: AuthCategory.tool,
  provider: 'test-provider',
  providerType: 'builtin',
} satisfies PluginPayload

const credentialInfo =
  consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credential.info.get
const oauthClientSchema =
  consoleQuery.workspaces.current.toolProvider.builtin.byProvider.oauth.clientSchema.get

const categories = [
  {
    category: AuthCategory.tool,
    path: '/workspaces/current/tool-provider/builtin/owner',
    defaultPath: 'default-credential',
    keys: (provider: string) => [
      consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credential.info.get.key({
        input: { params: { provider } },
      }),
      consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credentials.get.key({
        input: { params: { provider } },
      }),
    ],
  },
  {
    category: AuthCategory.datasource,
    path: '/auth/plugin/datasource/owner',
    defaultPath: 'default',
    keys: (provider: string) => [
      consoleQuery.auth.plugin.datasource.byProviderId.get.key({
        input: { params: { provider_id: provider } },
      }),
    ],
  },
]

const renderWithClient = <T>(hook: () => T) => {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const rendered = renderHook(hook, {
    wrapper: ({ children }) =>
      createElement(QueryClientProvider, { client: queryClient }, children),
  })
  return { ...rendered, queryClient }
}

describe('use-credential hooks', () => {
  beforeEach(() => {
    mockRequest.mockReset()
  })

  afterEach(() => {
    mockRequest.mockReset()
    vi.restoreAllMocks()
  })

  describe('useGetPluginCredentialInfoHook', () => {
    it('should load the tool credential info with the included credential IDs', async () => {
      // Queries stay pending; this spec only asserts which cache entries the hook owns.
      mockRequest.mockReturnValue(new Promise<Response>(() => {}))
      const { queryClient } = renderWithClient(() =>
        useGetPluginCredentialInfoHook(toolPayload, true, ['credential-1', '']),
      )
      // The console contract loads lazily, so let the request reach this test's mock.
      await waitFor(() => expect(mockRequest).toHaveBeenCalledTimes(1))
      expect(
        queryClient.getQueryState(
          credentialInfo.queryKey({
            input: {
              params: { provider: toolPayload.provider },
              query: { include_credential_ids: ['credential-1'] },
            },
          }),
        ),
      ).toBeDefined()
    })

    it('should not request credential info when disabled', () => {
      const { result } = renderWithClient(() => useGetPluginCredentialInfoHook(toolPayload, false))
      expect(result.current.fetchStatus).toBe('idle')
      expect(mockRequest).not.toHaveBeenCalled()
    })
  })

  describe('useInvalidPluginCredentialInfoHook', () => {
    it('should return a function that invalidates both credential info and tools', () => {
      const queryClient = new QueryClient()
      const builtInToolsKey = consoleQuery.workspaces.current.tools.builtin.get.queryKey()
      const customToolsKey = consoleQuery.workspaces.current.tools.api.get.queryKey()
      const infoKey = credentialInfo.queryKey({
        input: { params: { provider: toolPayload.provider } },
      })
      const includedInfoKey = credentialInfo.queryKey({
        input: {
          params: { provider: toolPayload.provider },
          query: { include_credential_ids: ['credential-1'] },
        },
      })
      const emptyInfo = {
        credentials: [],
        is_oauth_custom_client_enabled: false,
        supported_credential_types: [],
      }
      queryClient.setQueryData(builtInToolsKey, [])
      queryClient.setQueryData(customToolsKey, [])
      queryClient.setQueryData(infoKey, emptyInfo)
      queryClient.setQueryData(includedInfoKey, emptyInfo)
      const { result } = renderHook(() => useInvalidPluginCredentialInfoHook(toolPayload), {
        wrapper: ({ children }) =>
          createElement(QueryClientProvider, { client: queryClient }, children),
      })

      result.current()

      expect(queryClient.getQueryState(infoKey)?.isInvalidated).toBe(true)
      expect(queryClient.getQueryState(includedInfoKey)?.isInvalidated).toBe(true)
      expect(queryClient.getQueryState(builtInToolsKey)?.isInvalidated).toBe(true)
      expect(queryClient.getQueryState(customToolsKey)?.isInvalidated).toBe(false)
    })
  })

  describe('useGetPluginCredentialSchemaHook', () => {
    it.each([CredentialTypeEnum.API_KEY, CredentialTypeEnum.OAUTH2])(
      'should load the %s credential schema',
      async (credentialType) => {
        mockRequest.mockReturnValue(new Promise<Response>(() => {}))
        const { queryClient } = renderWithClient(() =>
          useGetPluginCredentialSchemaHook(toolPayload, credentialType),
        )
        await waitFor(() => expect(mockRequest).toHaveBeenCalledTimes(1))
        expect(
          queryClient.getQueryState(
            consoleQuery.workspaces.current.toolProvider.builtin.byProvider.credential.schema.byCredentialType.get.queryKey(
              {
                input: {
                  params: { provider: toolPayload.provider, credential_type: credentialType },
                },
              },
            ),
          ),
        ).toBeDefined()
      },
    )
  })

  describe('useGetPluginOAuthClientSchemaHook', () => {
    it('should load the OAuth client schema', async () => {
      mockRequest.mockReturnValue(new Promise<Response>(() => {}))
      const { queryClient } = renderWithClient(() => useGetPluginOAuthClientSchemaHook(toolPayload))
      await waitFor(() => expect(mockRequest).toHaveBeenCalledTimes(1))
      expect(
        queryClient.getQueryState(
          oauthClientSchema.queryKey({ input: { params: { provider: toolPayload.provider } } }),
        ),
      ).toBeDefined()
    })

    it('should disable the service query when OAuth data is provided by the caller', () => {
      const { result } = renderWithClient(() =>
        useGetPluginOAuthClientSchemaHook(toolPayload, false),
      )

      expect(result.current.fetchStatus).toBe('idle')
      expect(mockRequest).not.toHaveBeenCalled()
    })
  })

  describe('credential command mutations', () => {
    it.each(categories)(
      'routes $category credential commands and refreshes only that provider',
      async ({ category, path, defaultPath, keys }) => {
        const { queryClient, wrapper } = createConsoleQueryWrapper()
        const { result, unmount } = renderHook(
          () => ({
            remove: useDeletePluginCredentialHook({ category, provider: 'owner' }),
            setDefault: useSetPluginDefaultCredentialHook({ category, provider: 'owner' }),
          }),
          { wrapper },
        )
        try {
          for (const operation of ['default', 'delete'] as const) {
            const affected = keys('owner')
            const unrelated = keys('other')
            for (const key of [...affected, ...unrelated])
              queryClient.setQueryData(key, { cached: true })
            mockRequest.mockReset().mockResolvedValueOnce(Response.json({ result: 'success' }))
            await act(async () => {
              if (operation === 'default')
                await result.current.setDefault.mutateAsync('credential-1')
              else await result.current.remove.mutateAsync({ credential_id: 'credential-1' })
            })
            expect(mockRequest).toHaveBeenCalledTimes(1)
            const [url, , options] = mockRequest.mock.calls[0]!
            expect(new URL(url).pathname).toBe(
              `/console/api${path}/${operation === 'default' ? defaultPath : 'delete'}`,
            )
            expect(options?.request?.method).toBe('POST')
            expect(await options?.request?.json()).toEqual(
              operation === 'default' ? { id: 'credential-1' } : { credential_id: 'credential-1' },
            )
            for (const key of affected)
              expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
            for (const key of unrelated)
              expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
          }
        } finally {
          unmount()
          queryClient.clear()
        }
      },
    )

    it.each(categories)(
      'preserves $category cached credentials when the mutation fails',
      async ({ category, keys }) => {
        vi.spyOn(console, 'error').mockImplementation(() => {})
        const { queryClient, wrapper } = createConsoleQueryWrapper()
        const affected = keys('owner')
        for (const key of affected) queryClient.setQueryData(key, { cached: true })
        mockRequest.mockRejectedValue(new Error('Request rejected'))
        const { result, unmount } = renderHook(
          () => useDeletePluginCredentialHook({ category, provider: 'owner' }),
          { wrapper },
        )
        try {
          await act(async () => {
            await expect(
              result.current.mutateAsync({ credential_id: 'credential-1' }),
            ).rejects.toThrow('Request rejected')
          })
          for (const key of affected)
            expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
        } finally {
          unmount()
          queryClient.clear()
        }
      },
    )

    it.each([
      { category: AuthCategory.model, provider: 'owner' },
      { category: AuthCategory.trigger, provider: 'owner' },
      { category: AuthCategory.tool, provider: '' },
    ] satisfies PluginPayload[])(
      'does not send unsupported credential commands ($category, $provider)',
      async (payload) => {
        const { queryClient, wrapper } = createConsoleQueryWrapper()
        const { result, unmount } = renderHook(
          () => ({
            remove: useDeletePluginCredentialHook(payload),
            setDefault: useSetPluginDefaultCredentialHook(payload),
          }),
          { wrapper },
        )
        try {
          await expect(
            result.current.remove.mutateAsync({ credential_id: 'credential-1' }),
          ).rejects.toThrow()
          await expect(result.current.setDefault.mutateAsync('credential-1')).rejects.toThrow()
          expect(mockRequest).not.toHaveBeenCalled()
        } finally {
          unmount()
          queryClient.clear()
        }
      },
    )

    it.each(categories)(
      'saves and removes $category OAuth client configuration',
      async ({ category, path, keys }) => {
        const { queryClient, wrapper } = createConsoleQueryWrapper()
        const oauthKeys = (provider: string) =>
          category === AuthCategory.tool
            ? [
                consoleQuery.workspaces.current.toolProvider.builtin.byProvider.oauth.clientSchema.get.key(
                  { input: { params: { provider } } },
                ),
                consoleQuery.workspaces.current.toolProvider.builtin.byProvider.oauth.customClient.get.key(
                  { input: { params: { provider } } },
                ),
              ]
            : keys(provider)
        const { result, unmount } = renderHook(
          () => ({
            save: useSetPluginOAuthCustomClientHook({ category, provider: 'owner' }),
            remove: useDeletePluginOAuthCustomClientHook({ category, provider: 'owner' }),
          }),
          { wrapper },
        )
        try {
          const affected = oauthKeys('owner')
          const unrelated = oauthKeys('other')
          const resetCaches = () => {
            for (const key of [...affected, ...unrelated])
              queryClient.setQueryData(key, { cached: true })
            mockRequest.mockReset().mockResolvedValueOnce(Response.json({ result: 'success' }))
          }
          const customClientPath = `/console/api${path}/${category === AuthCategory.tool ? 'oauth/' : ''}custom-client`
          const body = {
            client_params: { client_id: 'test-client' },
            enable_oauth_custom_client: false,
          }

          resetCaches()
          await act(async () => {
            await result.current.save.mutateAsync(body)
          })
          expect(mockRequest).toHaveBeenCalledTimes(1)
          const [saveUrl, , saveOptions] = mockRequest.mock.calls[0]!
          expect(new URL(saveUrl).pathname).toBe(customClientPath)
          expect(saveOptions?.request?.method).toBe('POST')
          expect(await saveOptions?.request?.json()).toEqual(body)
          for (const key of affected)
            expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
          for (const key of unrelated)
            expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)

          resetCaches()
          await act(async () => {
            await result.current.remove.mutateAsync()
          })
          expect(mockRequest).toHaveBeenCalledTimes(1)
          const [deleteUrl, , deleteOptions] = mockRequest.mock.calls[0]!
          expect(new URL(deleteUrl).pathname).toBe(customClientPath)
          expect(deleteOptions?.request?.method).toBe('DELETE')
          expect(await deleteOptions?.request?.text()).toBe('')
          for (const key of affected)
            expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
          for (const key of unrelated)
            expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
        } finally {
          unmount()
          queryClient.clear()
        }
      },
    )

    it.each(categories)(
      'adds and renames $category credentials with generated payloads',
      async ({ category, path, keys }) => {
        const { queryClient, wrapper } = createConsoleQueryWrapper()
        const { result, unmount } = renderHook(
          () => ({
            add: useAddPluginCredentialHook({ category, provider: 'owner' }),
            update: useUpdatePluginCredentialHook({ category, provider: 'owner' }),
          }),
          { wrapper },
        )
        try {
          const operations = [
            {
              operation: 'add' as const,
              run: () =>
                result.current.add.mutateAsync({
                  type: 'api-key',
                  credentials: { api_key: 'test-key' },
                  name: 'New credential',
                  visibility: 'only_me',
                }),
              status: 200,
              expectedBody: {
                credentials: { api_key: 'test-key' },
                name: 'New credential',
                ...(category === AuthCategory.tool
                  ? { type: 'api-key', visibility: 'only_me' }
                  : {}),
              },
            },
            {
              operation: 'update' as const,
              run: () =>
                result.current.update.mutateAsync({
                  credential_id: 'credential-1',
                  name: 'Renamed',
                }),
              status: category === AuthCategory.datasource ? 201 : 200,
              expectedBody: { credential_id: 'credential-1', name: 'Renamed' },
            },
          ]
          for (const { operation, run, status, expectedBody } of operations) {
            for (const key of [...keys('owner'), ...keys('other')])
              queryClient.setQueryData(key, { cached: true })
            mockRequest
              .mockReset()
              .mockResolvedValueOnce(Response.json({ result: 'success' }, { status }))
            await act(async () => {
              await run()
            })
            expect(mockRequest).toHaveBeenCalledTimes(1)
            const [url, , options] = mockRequest.mock.calls[0]!
            expect(new URL(url).pathname).toBe(
              `/console/api${path}${operation === 'add' && category === AuthCategory.datasource ? '' : `/${operation}`}`,
            )
            expect(await options?.request?.json()).toEqual(expectedBody)
            for (const key of keys('owner'))
              expect(queryClient.getQueryState(key)?.isInvalidated).toBe(true)
            for (const key of keys('other'))
              expect(queryClient.getQueryState(key)?.isInvalidated).toBe(false)
          }
        } finally {
          unmount()
          queryClient.clear()
        }
      },
    )

    it.each(categories)(
      'requests a fresh $category OAuth URL with the selected visibility',
      async ({ category }) => {
        const { queryClient, wrapper } = createConsoleQueryWrapper()
        const { result, unmount } = renderHook(
          () => useGetPluginOAuthUrlHook({ category, provider: 'owner' }),
          { wrapper },
        )
        try {
          for (const visibility of ['only_me', 'all_team_members'] as const) {
            mockRequest.mockResolvedValueOnce(
              Response.json({ authorization_url: `https://example.com/oauth/${visibility}` }),
            )
            await act(async () => {
              await expect(result.current.mutateAsync({ visibility })).resolves.toMatchObject({
                authorization_url: `https://example.com/oauth/${visibility}`,
              })
            })
          }
          expect(mockRequest).toHaveBeenCalledTimes(2)
          for (const [index, [url, , options]] of mockRequest.mock.calls.entries()) {
            const target = new URL(url)
            expect(target.pathname).toBe(
              `/console/api/oauth/plugin/owner/${category === AuthCategory.tool ? 'tool/authorization-url' : 'datasource/get-authorization-url'}`,
            )
            expect(target.searchParams.get('visibility')).toBe(
              index === 0 ? 'only_me' : 'all_team_members',
            )
            expect(options?.request?.method).toBe('GET')
          }
          await waitFor(() => expect(result.current.isPending).toBe(false))
        } finally {
          unmount()
          queryClient.clear()
        }
      },
    )
  })
})
