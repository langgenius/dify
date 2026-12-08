import type { WebAppSiteResponse } from '@dify/contracts/api/web/types.gen'
import type { ReactNode } from 'react'
import type { AppConversationData, ConversationItem } from '@/models/share'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { ACCESS_TOKEN_LOCAL_STORAGE_NAME } from '@/config'
import { httpErrorFromResponse } from '@/service/http-error'
import {
  AppSourceType,
  fetchChatList,
  fetchConversations,
  generationConversationName,
} from './share'
import {
  EnvironmentConversationNotFoundError,
  humanInputFormQueryOptions,
  shareChatListQueryOptions,
  shareConversationNameQueryOptions,
  shareConversationsQueryOptions,
  shareQueryKeys,
  webAppAccessModeQueryOptions,
  webAppAccountStatusQueryOptions,
  webAppInfoQueryOptions,
  webAppMetaQueryOptions,
  webAppParamsQueryOptions,
} from './share-queries'
import { webAppQuery } from './webapp'
import {
  getWebAppAuthSessionSnapshot,
  setWebAppAccessToken,
  subscribeWebAppAuthSession,
} from './webapp-auth'

vi.mock('./share', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./share')>()
  return {
    ...actual,
    fetchChatList: vi.fn(),
    fetchConversations: vi.fn(),
    generationConversationName: vi.fn(),
  }
})

beforeEach(() => window.history.replaceState({}, '', '/'))
afterEach(() => {
  vi.restoreAllMocks()
  window.history.replaceState({}, '', '/')
})

const mockFetchConversations = vi.mocked(fetchConversations)
const mockFetchChatList = vi.mocked(fetchChatList)
const mockGenerationConversationName = vi.mocked(generationConversationName)

const createQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        retryDelay: 0,
      },
    },
  })

const createWrapper = (queryClient: QueryClient) => {
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}

const renderShareHook = <T,>(hook: () => T) => {
  const queryClient = createQueryClient()
  const wrapper = createWrapper(queryClient)
  return {
    queryClient,
    ...renderHook(hook, { wrapper }),
  }
}

const createConversationItem = (overrides: Partial<ConversationItem> = {}): ConversationItem => ({
  id: 'conversation-1',
  name: 'Conversation 1',
  inputs: null,
  introduction: 'Intro',
  ...overrides,
})

const createConversationData = (
  overrides: Partial<AppConversationData> = {},
): AppConversationData => ({
  data: [createConversationItem()],
  has_more: false,
  limit: 20,
  ...overrides,
})

describe('shareQueryKeys and webAppQuery address isolation', () => {
  it('should isolate web app metadata and shared conversation keys by complete address', () => {
    const firstAddress = { kind: 'environment' as const, code: 'webapp' }
    const secondAddress = { kind: 'default' as const, code: 'webapp' }

    window.history.replaceState({}, '', '/environment/chat/webapp')
    const envAccessModeKey = webAppAccessModeQueryOptions('webapp').queryKey
    const envInfoKey = webAppInfoQueryOptions().queryKey
    const envMetaKey = webAppMetaQueryOptions().queryKey

    window.history.replaceState({}, '', '/chat/webapp')
    const defaultAccessModeKey = webAppAccessModeQueryOptions('webapp').queryKey
    const defaultInfoKey = webAppInfoQueryOptions().queryKey
    const defaultMetaKey = webAppMetaQueryOptions().queryKey

    expect(envAccessModeKey).not.toEqual(defaultAccessModeKey)
    expect(envInfoKey).not.toEqual(defaultInfoKey)
    expect(envMetaKey).not.toEqual(defaultMetaKey)

    const params = { appSourceType: AppSourceType.webApp, appId: 'app-1' }
    expect(shareQueryKeys.conversationList(firstAddress, params)).not.toEqual(
      shareQueryKeys.conversationList(secondAddress, params),
    )
  })
})

describe('webAppQuery-backed share query options and hooks', () => {
  it('configures webAppAccessModeQueryOptions with skipToken and non-cached policy', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json({ accessMode: 'public' }))

    const disabledOptions = webAppAccessModeQueryOptions(null)
    const { result: disabledResult } = renderShareHook(() => useQuery(disabledOptions))
    await waitFor(() => expect(disabledResult.current.fetchStatus).toBe('idle'))
    expect(fetchSpy).not.toHaveBeenCalled()

    const enabledOptions = webAppAccessModeQueryOptions('app-1')
    expect(enabledOptions.staleTime).toBe(0)
    expect(enabledOptions.gcTime).toBe(0)
    const { result } = renderShareHook(() => useQuery(enabledOptions))
    await waitFor(() => expect(result.current.data).toEqual({ accessMode: 'public' }))
    expect(new URL((fetchSpy.mock.calls[0]![0] as Request).url).pathname).toBe(
      '/api/webapp/access-mode',
    )
  })

  it('normalizes webAppMetaQueryOptions and routes webAppInfoQueryOptions through active WebApp scope', async () => {
    window.history.replaceState({}, '', '/environment/chat/environment-app')
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json({}))
      .mockResolvedValueOnce(
        Response.json({
          app_id: 'environment-app',
          can_replace_logo: false,
          custom_config: null,
          enable_site: true,
          mode: 'chat',
          plan: 'basic',
          site: { chat_color_theme_inverted: false, title: 'Env App' },
        }),
      )

    const metaHook = renderShareHook(() => useQuery(webAppMetaQueryOptions()))
    await waitFor(() => expect(metaHook.result.current.data).toEqual({ tool_icons: {} }))

    const infoHook = renderShareHook(() => useQuery(webAppInfoQueryOptions()))
    await waitFor(() => expect(infoHook.result.current.data?.app_id).toBe('environment-app'))

    expect(
      fetchSpy.mock.calls.map(([request]) => new URL((request as Request).url).pathname),
    ).toEqual(['/api/environment/environment-app/meta', '/api/environment/environment-app/site'])
  })

  it('configures humanInputFormQueryOptions with skipToken and retry=false', async () => {
    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json({ form_content: 'review' }))

    const { result: disabled } = renderShareHook(() => useQuery(humanInputFormQueryOptions('')))
    await waitFor(() => expect(disabled.current.fetchStatus).toBe('idle'))
    expect(fetchSpy).not.toHaveBeenCalled()

    const formOptions = humanInputFormQueryOptions('tok-1')
    expect(formOptions.retry).toBe(false)
    const { result } = renderShareHook(() => useQuery(formOptions))
    await waitFor(() => expect(result.current.data).toEqual({ form_content: 'review' }))
    expect(new URL((fetchSpy.mock.calls[0]![0] as Request).url).pathname).toBe(
      '/api/form/human_input/tok-1',
    )
  })

  it('scopes webAppParamsQueryOptions and webAppAccountStatusQueryOptions via withWebAppQueryScope without manual keys', async () => {
    const address = { kind: 'default', code: 'scoped-app' } as const
    window.history.replaceState({}, '', '/chat/scoped-app')
    setWebAppAccessToken('token-1', 'end_user')
    const authSession = getWebAppAuthSessionSnapshot()
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json({ user_input_form: [] }))
      .mockResolvedValueOnce(Response.json({ logged_in: true, app_logged_in: true }))

    const { queryClient } = renderShareHook(() => ({
      params: useQuery(webAppParamsQueryOptions(address, authSession)),
      status: useQuery(webAppAccountStatusQueryOptions(address, authSession)),
    }))

    const paramsKey = webAppQuery.parameters.get.queryOptions({
      context: { address, authSession },
    }).queryKey
    const statusKey = webAppQuery.login.status.get.queryOptions({
      input: { query: { mode: 'end_user', app_code: address.code } },
      context: { address, authSession },
    }).queryKey

    await waitFor(() => {
      expect(queryClient.getQueryState(paramsKey)?.status).toBe('success')
      expect(queryClient.getQueryState(statusKey)?.status).toBe('success')
    })
  })

  it('isolates cached /site, /meta, and access-mode queries across account switches even during the five-minute freshness window', async ({
    onTestFinished,
  }) => {
    localStorage.clear()
    sessionStorage.clear()
    onTestFinished(() => {
      localStorage.clear()
      sessionStorage.clear()
    })
    onTestFinished(subscribeWebAppAuthSession(() => undefined))

    window.history.replaceState({}, '', '/chat/account-isolated-app')
    setWebAppAccessToken('account-a-token', 'end_user')

    const freshClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
          staleTime: 5 * 60 * 1000,
        },
      },
    })
    onTestFinished(() => freshClient.clear())

    const createSitePayload = (endUserId: string): WebAppSiteResponse => ({
      app_id: 'account-isolated-app',
      can_replace_logo: false,
      custom_config: null,
      enable_site: true,
      end_user_id: endUserId,
      mode: 'chat',
      plan: 'basic',
      site: { chat_color_theme_inverted: false, title: 'Isolated App' },
    })

    const fetchSpy = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json(createSitePayload('end-user-a')))
      .mockResolvedValueOnce(Response.json(createSitePayload('end-user-b')))

    const accountAInfoOptions = webAppInfoQueryOptions()
    const accountAMetaKey = webAppMetaQueryOptions().queryKey
    const accountAAccessModeKey = webAppAccessModeQueryOptions('account-isolated-app').queryKey
    const formKeyBeforeSwitch = humanInputFormQueryOptions('tok-1').queryKey

    await expect(freshClient.query(accountAInfoOptions)).resolves.toMatchObject({
      end_user_id: 'end-user-a',
    })

    // Simulate another tab updating the account token.
    localStorage.setItem(ACCESS_TOKEN_LOCAL_STORAGE_NAME, 'account-b-token')
    window.dispatchEvent(
      new StorageEvent('storage', {
        key: ACCESS_TOKEN_LOCAL_STORAGE_NAME,
        oldValue: 'account-a-token',
        newValue: 'account-b-token',
        storageArea: localStorage,
      }),
    )

    const accountBInfoOptions = webAppInfoQueryOptions()
    expect(accountBInfoOptions.queryKey).not.toEqual(accountAInfoOptions.queryKey)
    expect(webAppMetaQueryOptions().queryKey).not.toEqual(accountAMetaKey)
    expect(webAppAccessModeQueryOptions('account-isolated-app').queryKey).not.toEqual(
      accountAAccessModeKey,
    )
    expect(humanInputFormQueryOptions('tok-1').queryKey).toEqual(formKeyBeforeSwitch)

    // Executing pre-switch options after an account change is aborted by the transport.
    await expect(freshClient.query({ ...accountAInfoOptions, staleTime: 0 })).rejects.toMatchObject(
      { name: 'AbortError' },
    )

    // Querying with fresh options on the same QueryClient never reuses Account A's /site response.
    await expect(freshClient.query(accountBInfoOptions)).resolves.toMatchObject({
      end_user_id: 'end-user-b',
    })
    expect(fetchSpy).toHaveBeenCalledTimes(2)
  })
})

// Scenario: share conversation list queries behave consistently with params and enablement.
describe('shareConversationsQueryOptions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should fetch conversations when enabled for non-installed apps', async () => {
    // Arrange
    const params = {
      appId: undefined,
      pinned: true,
      limit: 50,
      appSourceType: AppSourceType.webApp,
    }
    const response = createConversationData()
    mockFetchConversations.mockResolvedValueOnce(response)

    // Act
    const { result, queryClient } = renderShareHook(() =>
      useQuery(shareConversationsQueryOptions(params)),
    )

    // Assert
    await waitFor(() => {
      expect(mockFetchConversations).toHaveBeenCalledWith(
        AppSourceType.webApp,
        undefined,
        undefined,
        true,
        50,
      )
    })
    await waitFor(() => {
      expect(result.current.data).toEqual(response)
    })
    expect(
      queryClient.getQueryCache().find({ queryKey: shareQueryKeys.conversationList(null, params) }),
    ).toBeDefined()
  })

  it('should not fetch conversations when installed app lacks appId', async () => {
    // Arrange
    const params = {
      appId: undefined,
      appSourceType: AppSourceType.installedApp,
    }

    // Act
    const { result } = renderShareHook(() => useQuery(shareConversationsQueryOptions(params)))

    // Assert
    await waitFor(() => {
      expect(result.current.fetchStatus).toBe('idle')
    })
    expect(mockFetchConversations).not.toHaveBeenCalled()
  })
})

// Scenario: chat list queries respect conversation ID and app installation rules.
describe('shareChatListQueryOptions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.replaceState({}, '', '/')
  })

  it('should fetch chat list when conversationId is provided', async () => {
    // Arrange
    const params = {
      conversationId: 'conversation-1',
      appId: 'app-1',
      appSourceType: AppSourceType.installedApp,
    }
    const response = { data: [] }
    mockFetchChatList.mockResolvedValueOnce(response)

    // Act
    const { result } = renderShareHook(() => useQuery(shareChatListQueryOptions(params)))

    // Assert
    await waitFor(() => {
      expect(mockFetchChatList).toHaveBeenCalledWith(
        'conversation-1',
        AppSourceType.installedApp,
        'app-1',
      )
    })
    await waitFor(() => {
      expect(result.current.data).toEqual(response)
    })
  })

  it('should not fetch chat list when conversationId is empty', async () => {
    // Arrange
    const params = {
      conversationId: '',
      appId: undefined,
      appSourceType: AppSourceType.webApp,
    }

    // Act
    const { result } = renderShareHook(() => useQuery(shareChatListQueryOptions(params)))

    // Assert
    await waitFor(() => {
      expect(result.current.fetchStatus).toBe('idle')
    })
    expect(mockFetchChatList).not.toHaveBeenCalled()
  })

  it('should translate a missing Environment conversation', async () => {
    window.history.replaceState({}, '', '/environment/workflow/environment-code')
    const params = {
      conversationId: 'stale-conversation',
      appId: 'app-1',
      appSourceType: AppSourceType.webApp,
    }
    const response = new Response(JSON.stringify({ reason: 'APPDEPLOY_CONVERSATION_NOT_FOUND' }), {
      status: 404,
    })
    const apiError = await httpErrorFromResponse(response)
    mockFetchChatList.mockRejectedValue(apiError)

    const { result } = renderShareHook(() => useQuery(shareChatListQueryOptions(params)))

    await waitFor(() => {
      expect(result.current.error).toBeInstanceOf(EnvironmentConversationNotFoundError)
    })
    expect(mockFetchChatList).toHaveBeenCalledTimes(1)
  })

  it('should preserve other Environment errors', async () => {
    window.history.replaceState({}, '', '/environment/workflow/environment-code')
    const params = {
      conversationId: 'conversation-1',
      appId: 'app-1',
      appSourceType: AppSourceType.webApp,
    }
    const response = new Response(JSON.stringify({ reason: 'OTHER_ERROR' }), { status: 404 })
    const apiError = await httpErrorFromResponse(response)
    mockFetchChatList.mockRejectedValue(apiError)

    const { result } = renderShareHook(() => useQuery(shareChatListQueryOptions(params)))

    await waitFor(() => {
      expect(result.current.error).toBe(apiError)
    })
    expect(mockFetchChatList).toHaveBeenCalledTimes(1)
  })

  it('should preserve ordinary WebApp handling for the same 404 reason', async () => {
    window.history.replaceState({}, '', '/chatbot/webapp-code')
    const params = {
      conversationId: 'conversation-1',
      appSourceType: AppSourceType.webApp,
    }
    const response = new Response(JSON.stringify({ reason: 'APPDEPLOY_CONVERSATION_NOT_FOUND' }), {
      status: 404,
    })
    const apiError = await httpErrorFromResponse(response)
    mockFetchChatList.mockRejectedValue(apiError)

    const { result } = renderShareHook(() => useQuery(shareChatListQueryOptions(params)))

    await waitFor(() => {
      expect(result.current.error).toBe(apiError)
    })
    expect(mockFetchChatList).toHaveBeenCalledTimes(1)
  })

  it('should always consider data stale to ensure fresh data on conversation switch (GitHub #30378)', async () => {
    // This test verifies that chat list data is always considered stale (staleTime: 0)
    // which ensures fresh data is fetched when switching back to a conversation.
    // Without this, users would see outdated messages until double-switching.
    const queryClient = createQueryClient()
    const wrapper = createWrapper(queryClient)
    const params = {
      conversationId: 'conversation-1',
      appId: undefined,
      appSourceType: AppSourceType.webApp,
    }
    const initialResponse = { data: [{ id: '1', content: 'initial' }] }
    const updatedResponse = {
      data: [
        { id: '1', content: 'initial' },
        { id: '2', content: 'new message' },
      ],
    }

    // First fetch
    mockFetchChatList.mockResolvedValueOnce(initialResponse)
    const { result, unmount } = renderHook(() => useQuery(shareChatListQueryOptions(params)), {
      wrapper,
    })

    await waitFor(() => {
      expect(result.current.data).toEqual(initialResponse)
    })
    expect(mockFetchChatList).toHaveBeenCalledTimes(1)

    // Unmount (simulates switching away from conversation)
    unmount()

    // Remount with same params (simulates switching back)
    // With staleTime: 0, this should trigger a background refetch
    mockFetchChatList.mockResolvedValueOnce(updatedResponse)
    const { result: result2 } = renderHook(() => useQuery(shareChatListQueryOptions(params)), {
      wrapper,
    })

    // Should immediately return cached data
    expect(result2.current.data).toEqual(initialResponse)

    // Should trigger background refetch due to staleTime: 0
    await waitFor(() => {
      expect(mockFetchChatList).toHaveBeenCalledTimes(2)
    })

    // Should update with fresh data
    await waitFor(() => {
      expect(result2.current.data).toEqual(updatedResponse)
    })
  })
})

// Scenario: conversation name queries follow enabled flags and installation constraints.
describe('shareConversationNameQueryOptions', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('should fetch conversation name when enabled and conversationId exists', async () => {
    // Arrange
    const params = {
      conversationId: 'conversation-2',
      appId: undefined,
      appSourceType: AppSourceType.webApp,
    }
    const response = createConversationItem({ id: 'conversation-2', name: 'Generated' })
    mockGenerationConversationName.mockResolvedValueOnce(response)

    // Act
    const { result } = renderShareHook(() => useQuery(shareConversationNameQueryOptions(params)))

    // Assert
    await waitFor(() => {
      expect(mockGenerationConversationName).toHaveBeenCalledWith(
        AppSourceType.webApp,
        undefined,
        'conversation-2',
      )
    })
    await waitFor(() => {
      expect(result.current.data).toEqual(response)
    })
  })

  it('should not fetch conversation name when disabled via options', async () => {
    // Arrange
    const params = {
      conversationId: 'conversation-3',
      appId: undefined,
      appSourceType: AppSourceType.webApp,
    }

    // Act
    const { result } = renderShareHook(() =>
      useQuery(shareConversationNameQueryOptions(params, { enabled: false })),
    )

    // Assert
    await waitFor(() => {
      expect(result.current.fetchStatus).toBe('idle')
    })
    expect(mockGenerationConversationName).not.toHaveBeenCalled()
  })
})

// Scenario: the conversations key prefix covers every share conversation list.
describe('shareQueryKeys.conversations', () => {
  it('should invalidate share conversation lists without touching app metadata', async () => {
    // Arrange
    const queryClient = createQueryClient()
    const firstKey = shareQueryKeys.conversationList(
      { kind: 'default', code: 'first' },
      { appSourceType: AppSourceType.webApp },
    )
    const secondKey = shareQueryKeys.conversationList(
      { kind: 'environment', code: 'second' },
      { appSourceType: AppSourceType.webApp },
    )
    window.history.replaceState({}, '', '/chat/first')
    const metadataKey = webAppInfoQueryOptions().queryKey
    queryClient.setQueryData(firstKey, createConversationData())
    queryClient.setQueryData(secondKey, createConversationData())
    queryClient.setQueryData(metadataKey, {
      app_id: 'first',
      can_replace_logo: false,
      custom_config: null,
      enable_site: true,
      mode: 'chat',
      plan: 'basic',
      site: { chat_color_theme_inverted: false, title: 'First app' },
    })

    // Act
    await queryClient.invalidateQueries({ queryKey: shareQueryKeys.conversations })

    // Assert
    expect(queryClient.getQueryState(firstKey)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(secondKey)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(metadataKey)?.isInvalidated).toBe(false)
  })
})
