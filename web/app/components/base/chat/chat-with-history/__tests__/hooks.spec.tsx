import type { InstalledAppResponse } from '@dify/contracts/api/console/installed-apps/types.gen'
import type { ReactNode } from 'react'
import type { ChatConfig } from '../../types'
import type { AppConversationData, AppData, AppMeta, ConversationItem } from '@/models/share'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor as rtlWaitFor, screen } from '@testing-library/react'
import { AppToaster } from '@/app/notifications/app-toaster'
import { useWebAppStore } from '@/context/web-app-context'
import { httpErrorFromResponse } from '@/service/http-error'
import {
  AppSourceType,
  delConversation,
  fetchChatList,
  fetchConversations,
  generationConversationName,
  pinConversation,
  renameConversation,
  unpinConversation,
  updateFeedback,
} from '@/service/share'
import { shareQueryKeys } from '@/service/share-queries'
import { createDeferred } from '@/test/deferred'
import { createChatConfigFixture as createChatConfig } from '@/test/fixtures/chat'
import { createHumanInputFormFixture } from '@/test/fixtures/workflow-process'
import { CONVERSATION_ID_INFO, TAB_CONVERSATION_ID_INFO } from '../../constants'
import { useChatWithHistory } from '../hooks'

vi.mock('@/i18n/client', () => ({
  changeLanguage: vi.fn().mockResolvedValue(undefined),
}))

const initialAppState: {
  appInfo: AppData | null
  appMeta: AppMeta | null
  appParams: ChatConfig | null
} = {
  appInfo: null,
  appMeta: null,
  appParams: null,
}

vi.mock('@/service/share', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/share')>()
  return {
    ...actual,
    fetchChatList: vi.fn(),
    fetchConversations: vi.fn(),
    generationConversationName: vi.fn(),
    delConversation: vi.fn(),
    pinConversation: vi.fn(),
    renameConversation: vi.fn(),
    unpinConversation: vi.fn(),
    updateFeedback: vi.fn(),
  }
})

const mockFetchConversations = vi.mocked(fetchConversations)
const mockFetchChatList = vi.mocked(fetchChatList)
const mockGenerationConversationName = vi.mocked(generationConversationName)
const mockDelConversation = vi.mocked(delConversation)
const mockPinConversation = vi.mocked(pinConversation)
const mockUnpinConversation = vi.mocked(unpinConversation)
const mockRenameConversation = vi.mocked(renameConversation)
const mockUpdateFeedback = vi.mocked(updateFeedback)

const waitFor: typeof rtlWaitFor = (callback, options) =>
  rtlWaitFor(callback, { interval: 1, ...options })

const queryClients: QueryClient[] = []
const createQueryClient = () => {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        retryDelay: 0,
      },
    },
  })

  queryClients.push(client)
  return client
}

const createWrapper = (queryClient: QueryClient) => {
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>
      <AppToaster />
      {children}
    </QueryClientProvider>
  )
}

const renderWithClient = async <T,>(hook: () => T) => {
  useWebAppStore.setState(initialAppState)
  const queryClient = createQueryClient()
  const rendered = renderHook(hook, { wrapper: createWrapper(queryClient) })
  await waitFor(() => expect(queryClient.isFetching()).toBe(0))
  return { queryClient, ...rendered }
}

const setInputUrl = (inputs: Record<string, string>) => {
  window.history.replaceState({}, '', `/?${new URLSearchParams(inputs)}`)
}

const createConversationItem = (overrides: Partial<ConversationItem> = {}): ConversationItem => ({
  id: 'conversation-1',
  name: 'Conversation 1',
  inputs: null,
  introduction: '',
  ...overrides,
})

const createConversationData = (
  overrides: Partial<AppConversationData> = {},
): AppConversationData => ({
  data: [createConversationItem()],
  has_more: false,
  limit: 100,
  ...overrides,
})

const createInstalledAppInfo = (id: string, name = 'Installed App'): InstalledAppResponse => ({
  id,
  app_owner_tenant_id: 'tenant-id',
  editable: true,
  is_pinned: false,
  last_used_at: null,
  app: {
    id: `source-${id}`,
    name,
    description: 'Installed app description',
    mode: 'chat',
    icon_type: 'emoji',
    icon: '🤖',
    icon_background: '#fff',
    icon_url: null,
    use_icon_as_answer_icon: false,
  },
})

const setConversationIdInfo = (appId: string, conversationId: string) => {
  const value = {
    [appId]: {
      'user-1': conversationId,
      DEFAULT: conversationId,
    },
  }
  localStorage.setItem(CONVERSATION_ID_INFO, JSON.stringify(value))
}

describe('useChatWithHistory', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    for (const service of [
      mockFetchConversations,
      mockFetchChatList,
      mockGenerationConversationName,
      mockDelConversation,
      mockPinConversation,
      mockUnpinConversation,
      mockRenameConversation,
      mockUpdateFeedback,
    ])
      service.mockReset()
    mockFetchConversations.mockResolvedValue(createConversationData())
    mockFetchChatList.mockResolvedValue({ data: [] })
    window.history.replaceState({}, '', '/')
    localStorage.removeItem(CONVERSATION_ID_INFO)
    sessionStorage.removeItem(TAB_CONVERSATION_ID_INFO)
    localStorage.removeItem('webappSidebarCollapse')
    initialAppState.appInfo = {
      app_id: 'app-1',
      end_user_id: 'user-1',
      custom_config: null,
      site: {
        title: 'Test App',
        default_language: 'en-US',
      },
    }
    initialAppState.appMeta = {
      tool_icons: {},
    }
    initialAppState.appParams = null
    setConversationIdInfo('app-1', 'conversation-1')
  })

  afterEach(() => {
    queryClients.splice(0).forEach((client) => client.clear())
    vi.restoreAllMocks()
    localStorage.removeItem(CONVERSATION_ID_INFO)
    sessionStorage.removeItem(TAB_CONVERSATION_ID_INFO)
    localStorage.removeItem('webappSidebarCollapse')
  })

  describe('Share queries', () => {
    it('should load pinned, unpinned, and chat list data from share queries', async () => {
      // Arrange
      const pinnedData = createConversationData({
        data: [createConversationItem({ id: 'pinned-1', name: 'Pinned' })],
      })
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1', name: 'First' })],
      })
      mockFetchConversations.mockImplementation(
        async (_isInstalledApp, _appId, _lastId, pinned) => {
          return pinned ? pinnedData : listData
        },
      )
      mockFetchChatList.mockResolvedValue({ data: [] })

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      await waitFor(() => {
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          true,
          100,
        )
      })
      await waitFor(() => {
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          false,
          100,
        )
      })
      await waitFor(() => {
        expect(mockFetchChatList).toHaveBeenCalledWith(
          'conversation-1',
          AppSourceType.webApp,
          'app-1',
        )
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual(pinnedData.data)
      })
      await waitFor(() => {
        expect(result.current.conversationList).toEqual(listData.data)
      })
    })
  })

  describe('New conversation completion', () => {
    it('should invalidate share conversations and apply generated name', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1', name: 'First' })],
      })
      const generatedConversation = createConversationItem({
        id: 'conversation-new',
        name: 'Generated',
      })
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(generatedConversation)

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })

      // Assert
      await waitFor(() => {
        expect(mockGenerationConversationName).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          'conversation-new',
        )
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]).toEqual(generatedConversation)
      })
      expect(result.current.currentConversationId).toBe('conversation-new')
      expect(JSON.parse(localStorage.getItem(CONVERSATION_ID_INFO)!)['app-1']['user-1']).toBe(
        'conversation-new',
      )
      expect(JSON.parse(sessionStorage.getItem(TAB_CONVERSATION_ID_INFO)!)['app-1']['user-1']).toBe(
        'conversation-new',
      )
    })
    it('should show the reloaded list once it arrives after the generated name', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Generated' }),
      )
      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Generated'))

      // The conversation was pinned elsewhere: the next list no longer has it.
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      await act(() => queryClient.invalidateQueries({ queryKey: shareQueryKeys.conversations }))
      await waitFor(() =>
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1']),
      )
    })

    it('should keep a rename of the new conversation before the list includes it', async () => {
      mockFetchConversations.mockResolvedValue(createConversationData({ data: [] }))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Generated' }),
      )
      mockRenameConversation.mockResolvedValue(undefined)
      const { result } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Generated'))
      await act(async () => {
        await result.current.handleRenameConversation('conversation-new', 'Renamed', {
          onSuccess: vi.fn(),
        })
      })

      expect(result.current.conversationList[0]).toMatchObject({
        id: 'conversation-new',
        name: 'Renamed',
      })
    })

    it('should show the generated conversation when the conversation list fails to load', async () => {
      mockFetchConversations.mockRejectedValue(new Error('history unavailable'))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Generated' }),
      )
      const { result } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })

      await waitFor(() =>
        expect(result.current.conversationList.map(({ id, name }) => ({ id, name }))).toEqual([
          { id: 'conversation-new', name: 'Generated' },
        ]),
      )
    })

    it('should load the full list on the next mount after a failed list load', async () => {
      mockFetchConversations.mockRejectedValue(new Error('history unavailable'))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Generated' }),
      )
      const { result, queryClient, unmount } = await renderWithClient(() => useChatWithHistory())
      queryClient.setQueryDefaults(shareQueryKeys.conversations, { staleTime: 5 * 60 * 1000 })

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Generated'))
      unmount()

      mockFetchConversations.mockResolvedValue(
        createConversationData({
          data: [
            createConversationItem({ id: 'conversation-new', name: 'Generated' }),
            createConversationItem({ id: 'conversation-1' }),
          ],
        }),
      )
      const remounted = renderHook(() => useChatWithHistory(), {
        wrapper: createWrapper(queryClient),
      })

      await waitFor(() =>
        expect(remounted.result.current.conversationList.map(({ id }) => id)).toEqual([
          'conversation-new',
          'conversation-1',
        ]),
      )
    })

    it('should drop a late generated name after the conversation was left and pinned', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockResolvedValue(undefined)
      const { promise: generatedName, resolve: resolveGeneratedName } =
        createDeferred<ConversationItem>()
      mockGenerationConversationName.mockReturnValue(generatedName)
      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      act(() => {
        result.current.handleChangeConversation('conversation-1')
      })
      await act(() => result.current.handlePinConversation('conversation-new'))
      await waitFor(() =>
        expect(queryClient.isFetching({ queryKey: shareQueryKeys.conversations })).toBe(0),
      )
      await act(async () => {
        resolveGeneratedName(createConversationItem({ id: 'conversation-new', name: 'Generated' }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
    })

    it('should retry generating the conversation name after a transient failure', async () => {
      mockFetchConversations.mockResolvedValue(createConversationData({ data: [] }))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName
        .mockRejectedValueOnce(new Error('bad gateway'))
        .mockResolvedValueOnce(
          createConversationItem({ id: 'conversation-new', name: 'Generated' }),
        )
      const { result } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })

      await waitFor(
        () => expect(result.current.conversationList[0]).toMatchObject({ name: 'Generated' }),
        { timeout: 3000 },
      )
      expect(mockGenerationConversationName).toHaveBeenCalledTimes(2)
    })

    it('should keep a list that failed to load stale after a rename', async () => {
      mockFetchConversations.mockRejectedValue(new Error('history unavailable'))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Generated' }),
      )
      mockRenameConversation.mockResolvedValue(undefined)
      const { result, queryClient, unmount } = await renderWithClient(() => useChatWithHistory())
      queryClient.setQueryDefaults(shareQueryKeys.conversations, { staleTime: 5 * 60 * 1000 })

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Generated'))
      await act(async () => {
        await result.current.handleRenameConversation('conversation-new', 'Renamed', {
          onSuccess: vi.fn(),
        })
      })
      expect(result.current.conversationList[0]!.name).toBe('Renamed')

      unmount()
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      const remounted = renderHook(() => useChatWithHistory(), {
        wrapper: createWrapper(queryClient),
      })

      await waitFor(() =>
        expect(remounted.result.current.conversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ]),
      )
    })

    it('should drop a generated name that arrives after the chat unmounted', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      mockPinConversation.mockResolvedValue(undefined)
      mockFetchChatList.mockResolvedValue({ data: [] })
      const { promise: generatedName, resolve: resolveGeneratedName } =
        createDeferred<ConversationItem>()
      mockGenerationConversationName.mockReturnValue(generatedName)
      const { result, queryClient, unmount } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      unmount()
      const remounted = renderHook(() => useChatWithHistory(), {
        wrapper: createWrapper(queryClient),
      })
      await act(() => remounted.result.current.handlePinConversation('conversation-new'))
      await waitFor(() =>
        expect(queryClient.isFetching({ queryKey: shareQueryKeys.conversations })).toBe(0),
      )
      await act(async () => {
        resolveGeneratedName(createConversationItem({ id: 'conversation-new', name: 'Generated' }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      expect(remounted.result.current.conversationList.map(({ id }) => id)).toEqual([
        'conversation-1',
      ])
    })

    it('should keep a generated name that arrives after the list reload when changing conversation', async () => {
      mockFetchConversations.mockResolvedValue(createConversationData({ data: [] }))
      mockFetchChatList.mockResolvedValue({ data: [] })
      const { promise: generatedName, resolve: resolveGeneratedName } =
        createDeferred<ConversationItem>()
      mockGenerationConversationName.mockReturnValue(generatedName)
      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())

      mockFetchConversations.mockResolvedValue(
        createConversationData({
          data: [createConversationItem({ id: 'conversation-new', name: 'Original' })],
        }),
      )
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Original'))
      await act(async () => {
        resolveGeneratedName(createConversationItem({ id: 'conversation-new', name: 'Generated' }))
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Generated'))
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))

      act(() => {
        result.current.handleChangeConversation('conversation-new')
      })

      expect(result.current.conversationList[0]).toMatchObject({
        id: 'conversation-new',
        name: 'Generated',
      })
    })

    it('should keep the generated name when renaming another conversation', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Generated' }),
      )
      mockRenameConversation.mockResolvedValue(undefined)
      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())

      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]!.name).toBe('Generated'))
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))
      await act(async () => {
        await result.current.handleRenameConversation('conversation-1', 'Renamed', {
          onSuccess: vi.fn(),
        })
      })

      expect(result.current.conversationList.map(({ id, name }) => ({ id, name }))).toEqual([
        { id: 'conversation-new', name: 'Generated' },
        { id: 'conversation-1', name: 'Renamed' },
      ])
    })

    it('should drop a late generated name after the conversation was renamed', async () => {
      mockFetchConversations.mockResolvedValue(createConversationData({ data: [] }))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockResolvedValue(undefined)
      const { promise: generatedName, resolve: resolveGeneratedName } =
        createDeferred<ConversationItem>()
      mockGenerationConversationName.mockReturnValue(generatedName)
      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned
            ? []
            : [createConversationItem({ id: 'conversation-new', name: 'Original' })],
        }),
      )
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]?.name).toBe('Original'))
      await waitFor(() =>
        expect(queryClient.isFetching({ queryKey: shareQueryKeys.conversations })).toBe(0),
      )

      await act(async () => {
        await result.current.handleRenameConversation('conversation-new', 'Renamed', {
          onSuccess: vi.fn(),
        })
      })
      expect(result.current.conversationList[0]?.name).toBe('Renamed')

      await act(async () => {
        resolveGeneratedName(createConversationItem({ id: 'conversation-new', name: 'Generated' }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      expect(result.current.conversationList[0]).toMatchObject({
        id: 'conversation-new',
        name: 'Renamed',
      })
      expect(result.current.currentConversationItem).toMatchObject({
        id: 'conversation-new',
        name: 'Renamed',
      })
    })

    it('should still apply a late generated name after a rename attempt fails', async () => {
      mockFetchConversations.mockResolvedValue(createConversationData({ data: [] }))
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockRejectedValueOnce(new Error('Rename failed'))
      const { promise: generatedName, resolve: resolveGeneratedName } =
        createDeferred<ConversationItem>()
      mockGenerationConversationName.mockReturnValue(generatedName)
      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned
            ? []
            : [createConversationItem({ id: 'conversation-new', name: 'Original' })],
        }),
      )
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => expect(result.current.conversationList[0]?.name).toBe('Original'))
      await waitFor(() =>
        expect(queryClient.isFetching({ queryKey: shareQueryKeys.conversations })).toBe(0),
      )

      await act(async () => {
        await result.current.handleRenameConversation('conversation-new', 'Renamed', {
          onSuccess: vi.fn(),
        })
      })
      expect(result.current.conversationList[0]?.name).toBe('Original')

      await act(async () => {
        resolveGeneratedName(createConversationItem({ id: 'conversation-new', name: 'Generated' }))
      })

      await waitFor(() =>
        expect(result.current.conversationList[0]).toMatchObject({
          id: 'conversation-new',
          name: 'Generated',
        }),
      )
      expect(result.current.currentConversationItem).toMatchObject({
        id: 'conversation-new',
        name: 'Generated',
      })
    })
  })

  describe('Chat list gating', () => {
    it('should not refetch chat list when newConversationId matches current conversation', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1', name: 'First' })],
      })
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-1' }),
      )

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(mockFetchChatList).toHaveBeenCalledTimes(1)
      })

      // Act
      act(() => {
        result.current.handleNewConversationCompleted('conversation-1')
      })

      // Assert
      await waitFor(() => {
        expect(result.current.chatShouldReloadKey).toBe('')
      })
      expect(mockFetchChatList).toHaveBeenCalledTimes(1)
    })

    it('should clear a stale Environment selection when the server returns not found', async () => {
      window.history.replaceState({}, '', '/environment/workflow/environment-code')
      setConversationIdInfo('environment:environment-code', 'conversation-1')
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockRejectedValue(
        await httpErrorFromResponse(
          new Response(JSON.stringify({ reason: 'APPDEPLOY_CONVERSATION_NOT_FOUND' }), {
            status: 404,
          }),
        ),
      )

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(mockFetchChatList).toHaveBeenCalledTimes(1)
      })
      await waitFor(() => {
        expect(result.current.currentConversationId).toBe('')
      })
      expect(result.current.clearChatList).toBe(true)
      const storedSelections = JSON.parse(localStorage.getItem(CONVERSATION_ID_INFO)!)
      expect(storedSelections['environment:environment-code']['user-1']).toBe('')
    })

    it('should keep the selected Environment conversation for other errors', async () => {
      window.history.replaceState({}, '', '/environment/workflow/environment-code')
      setConversationIdInfo('environment:environment-code', 'conversation-1')
      mockFetchConversations.mockResolvedValue(createConversationData())
      const response = new Response(JSON.stringify({ reason: 'OTHER_ERROR' }), { status: 404 })
      mockFetchChatList.mockRejectedValue(response)

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(mockFetchChatList).toHaveBeenCalledTimes(1)
      })
      expect(result.current.currentConversationId).toBe('conversation-1')
      expect(result.current.clearChatList).toBe(false)
      expect(localStorage.getItem(CONVERSATION_ID_INFO)).toContain('conversation-1')
    })
  })

  describe('Conversation id persistence', () => {
    it('should prefer the current tab conversation over the last conversation', async () => {
      // Arrange
      sessionStorage.setItem(
        TAB_CONVERSATION_ID_INFO,
        JSON.stringify({
          'app-1': {
            'user-1': 'conversation-in-this-tab',
            DEFAULT: 'conversation-in-this-tab',
          },
        }),
      )
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      expect(result.current.currentConversationId).toBe('conversation-in-this-tab')
      expect(mockFetchChatList).toHaveBeenCalledWith(
        'conversation-in-this-tab',
        AppSourceType.webApp,
        'app-1',
      )
    })

    it('should preserve a new chat selection in the current tab', async () => {
      // Arrange
      sessionStorage.setItem(
        TAB_CONVERSATION_ID_INFO,
        JSON.stringify({
          'app-1': {
            'user-1': '',
            DEFAULT: '',
          },
        }),
      )
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      expect(result.current.currentConversationId).toBe('')
      expect(mockFetchChatList).not.toHaveBeenCalled()
    })

    it('should isolate built-in and Environment conversations in the same browser', async () => {
      window.history.replaceState({}, '', '/environment/chat/environment-code')
      localStorage.setItem(
        CONVERSATION_ID_INFO,
        JSON.stringify({
          'app-1': { 'user-1': 'built-in-conversation' },
          'environment:environment-code': { 'user-1': 'environment-conversation' },
        }),
      )
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      expect(result.current.currentConversationId).toBe('environment-conversation')
      expect(mockFetchChatList).toHaveBeenCalledWith(
        'environment-conversation',
        AppSourceType.webApp,
        'app-1',
      )
      expect(mockFetchChatList).not.toHaveBeenCalledWith(
        'built-in-conversation',
        AppSourceType.webApp,
        'app-1',
      )
    })

    it('should select by the current EndUser after access mode changes', async () => {
      window.history.replaceState({}, '', '/environment/chat/environment-code')
      initialAppState.appInfo = {
        ...initialAppState.appInfo!,
        end_user_id: 'authenticated-end-user',
      }
      localStorage.setItem(
        CONVERSATION_ID_INFO,
        JSON.stringify({
          'environment:environment-code': {
            'anonymous-end-user': 'anonymous-conversation',
            'authenticated-end-user': 'authenticated-conversation',
          },
        }),
      )
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      expect(result.current.currentConversationId).toBe('authenticated-conversation')
      expect(mockFetchChatList).not.toHaveBeenCalledWith(
        'anonymous-conversation',
        AppSourceType.webApp,
        'app-1',
      )
    })

    it('waits for the EndUser and then restores only that user’s conversation', async () => {
      initialAppState.appInfo = { ...initialAppState.appInfo!, end_user_id: undefined }
      localStorage.setItem(
        CONVERSATION_ID_INFO,
        JSON.stringify({
          'app-1': { DEFAULT: 'stale-conversation', 'user-1': 'personal-conversation' },
        }),
      )
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      expect(result.current.currentConversationId).toBe('')
      expect(mockFetchChatList).not.toHaveBeenCalled()

      act(() => {
        useWebAppStore
          .getState()
          .updateAppInfo({ ...initialAppState.appInfo!, end_user_id: 'user-1' })
      })
      await waitFor(() =>
        expect(result.current.currentConversationId).toBe('personal-conversation'),
      )
      await waitFor(() =>
        expect(mockFetchChatList).toHaveBeenCalledWith(
          'personal-conversation',
          AppSourceType.webApp,
          'app-1',
        ),
      )
      expect(mockFetchChatList).not.toHaveBeenCalledWith(
        'stale-conversation',
        AppSourceType.webApp,
        'app-1',
      )
    })

    it('should ignore last conversation updates from another tab', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.currentConversationId).toBe('conversation-1')
      })

      // Act: storage events are delivered to the other tabs, not the tab that made the write.
      act(() => {
        setConversationIdInfo('app-1', 'conversation-from-another-tab')
        window.dispatchEvent(
          new StorageEvent('storage', {
            key: CONVERSATION_ID_INFO,
            storageArea: localStorage,
          }),
        )
      })

      // Assert
      expect(result.current.currentConversationId).toBe('conversation-1')
      expect(mockFetchChatList).not.toHaveBeenCalledWith(
        'conversation-from-another-tab',
        AppSourceType.webApp,
        'app-1',
      )
    })
  })

  describe('Sidebar collapse', () => {
    it('persists collapse and expansion across remounts', async () => {
      const first = await renderWithClient(() => useChatWithHistory())
      act(() => first.result.current.handleSidebarCollapse(true))
      expect(localStorage.getItem('webappSidebarCollapse')).toBe('collapsed')
      first.unmount()
      const second = await renderWithClient(() => useChatWithHistory())
      expect(second.result.current.sidebarCollapseState).toBe(true)
      act(() => second.result.current.handleSidebarCollapse(false))
      expect(localStorage.getItem('webappSidebarCollapse')).toBe('expanded')
      second.unmount()
      const third = await renderWithClient(() => useChatWithHistory())
      expect(third.result.current.sidebarCollapseState).toBe(false)
    })
  })

  describe('Pin/Unpin conversation', () => {
    it('moves the conversation between lists after pinning and unpinning', async () => {
      let pinned = false
      const conversation = createConversationItem()
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, requestedPinned) =>
        createConversationData({ data: requestedPinned === pinned ? [conversation] : [] }),
      )
      mockPinConversation.mockImplementation(async () => {
        pinned = true
      })
      mockUnpinConversation.mockImplementation(async () => {
        pinned = false
      })
      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => expect(result.current.conversationList).toEqual([conversation]))
      await act(async () => {
        await result.current.handlePinConversation(conversation.id)
      })
      expect(mockPinConversation).toHaveBeenCalledWith(
        AppSourceType.webApp,
        'app-1',
        conversation.id,
      )
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([conversation])
        expect(result.current.conversationList).toEqual([])
      })
      await act(async () => {
        await result.current.handleUnpinConversation(conversation.id)
      })
      expect(mockUnpinConversation).toHaveBeenCalledWith(
        AppSourceType.webApp,
        'app-1',
        conversation.id,
      )
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList).toEqual([conversation])
      })
    })
  })

  describe('Delete conversation', () => {
    it('should call delConversation and invoke success callback', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockDelConversation.mockResolvedValue(undefined)
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      await act(async () => {
        await result.current.handleDeleteConversation('other-conversation', { onSuccess })
      })

      // Assert
      expect(mockDelConversation).toHaveBeenCalledWith(
        AppSourceType.webApp,
        'app-1',
        'other-conversation',
      )
      expect(onSuccess).toHaveBeenCalledTimes(1)
    })

    it('should skip deletion when conversationDeleting is true (guard)', async () => {
      // Arrange
      let resolveDelete!: () => void
      const deletePromise = new Promise<void>((resolve) => {
        resolveDelete = resolve
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      // First call blocks, second call should be rejected by guard
      mockDelConversation.mockReturnValueOnce(deletePromise)
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act: start first delete (does not immediately resolve, sets conversationDeleting=true)
      act(() => {
        result.current.handleDeleteConversation('other-conversation', { onSuccess })
      })

      // conversationDeleting is now true; second call should be skipped by guard
      await act(async () => {
        result.current.handleDeleteConversation('other-conversation', { onSuccess })
        resolveDelete()
      })

      // Only one actual delete call
      expect(mockDelConversation).toHaveBeenCalledTimes(1)
    })

    it('should call handleNewConversation when deleting the current conversation', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockDelConversation.mockResolvedValue(undefined)
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert current conversation is set
      await waitFor(() => {
        expect(result.current.currentConversationId).toBe('conversation-1')
      })

      // Act: delete the current conversation
      await act(async () => {
        await result.current.handleDeleteConversation('conversation-1', { onSuccess })
      })

      // Assert: handleNewConversation side-effect: clearChatList set to true
      await waitFor(() => {
        expect(result.current.clearChatList).toBe(true)
      })
    })
  })

  describe('Rename conversation', () => {
    it('should call renameConversation with new name and update list', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1', name: 'Old Name' })],
      })
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockResolvedValue(undefined)
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.conversationList).toHaveLength(1)
      })

      // Act
      await act(async () => {
        await result.current.handleRenameConversation('conversation-1', 'New Name', { onSuccess })
      })

      // Assert
      expect(mockRenameConversation).toHaveBeenCalledWith(
        AppSourceType.webApp,
        'app-1',
        'conversation-1',
        'New Name',
      )
      expect(onSuccess).toHaveBeenCalledTimes(1)
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('New Name')
      })
    })

    it('should update the pinned list when renaming a pinned conversation', async () => {
      // Arrange
      const pinnedData = createConversationData({
        data: [createConversationItem({ id: 'pinned-1', name: 'Old Pinned' })],
      })
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1', name: 'Unpinned' })],
      })
      mockFetchConversations.mockImplementation(async (_isInstalledApp, _appId, _lastId, pinned) =>
        pinned ? pinnedData : listData,
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockResolvedValue(undefined)

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.pinnedConversationList).toHaveLength(1)
      })

      // Act
      await act(async () => {
        await result.current.handleRenameConversation('pinned-1', 'New Pinned', {
          onSuccess: vi.fn(),
        })
      })

      // Assert
      await waitFor(() => {
        expect(result.current.pinnedConversationList[0]!.name).toBe('New Pinned')
      })
      expect(result.current.conversationList[0]!.name).toBe('Unpinned')
    })

    it('should not rename when new name is empty (whitespace)', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      await act(async () => {
        await result.current.handleRenameConversation('conversation-1', '   ', { onSuccess })
      })

      // Assert
      expect(mockRenameConversation).not.toHaveBeenCalled()
      expect(onSuccess).not.toHaveBeenCalled()
    })

    it('should skip second rename when conversationRenaming is true (guard)', async () => {
      // Arrange
      let resolveRename!: () => void
      const renamePromise = new Promise<void>((resolve) => {
        resolveRename = resolve
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockReturnValueOnce(renamePromise)
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act: start first rename (does not immediately resolve, sets conversationRenaming=true)
      act(() => {
        result.current.handleRenameConversation('conversation-1', 'Name A', { onSuccess })
      })

      // conversationRenaming is now true; second call should be skipped by guard
      await act(async () => {
        result.current.handleRenameConversation('conversation-1', 'Name B', { onSuccess })
        resolveRename()
      })

      // Only one actual rename call
      expect(mockRenameConversation).toHaveBeenCalledTimes(1)
    })

    it('allows renaming in a second installed app while an earlier installed app rename stays pending in the shared QueryClient', async () => {
      const pendingRenameA = createDeferred<void>()
      const pendingRenameB = createDeferred<void>()
      const installedAppA = createInstalledAppInfo('installed-app-a', 'Installed App A')
      const installedAppB = createInstalledAppInfo('installed-app-b', 'Installed App B')

      mockFetchConversations.mockImplementation(async (_source, targetAppId, _lastId, pinned) => {
        if (pinned) return createConversationData({ data: [] })
        return createConversationData({
          data: [
            createConversationItem({
              id: 'conversation-1',
              name: targetAppId === 'installed-app-a' ? 'App A Original' : 'App B Original',
            }),
          ],
        })
      })
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockImplementation(async (_source, targetAppId) => {
        if (targetAppId === 'installed-app-a') return pendingRenameA.promise
        return pendingRenameB.promise
      })

      useWebAppStore.setState(initialAppState)
      const queryClient = createQueryClient()

      const appAView = renderHook(() => useChatWithHistory(installedAppA), {
        wrapper: createWrapper(queryClient),
      })
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))
      await waitFor(() => {
        expect(appAView.result.current.conversationList[0]!.name).toBe('App A Original')
      })

      const onSuccessA = vi.fn()
      act(() => {
        void appAView.result.current.handleRenameConversation('conversation-1', 'App A Renamed', {
          onSuccess: onSuccessA,
        })
      })
      await waitFor(() => {
        expect(appAView.result.current.conversationRenaming).toBe(true)
        expect(mockRenameConversation).toHaveBeenCalledWith(
          AppSourceType.installedApp,
          'installed-app-a',
          'conversation-1',
          'App A Renamed',
        )
      })

      // Close dialog and navigate to installed app B while app A's rename mutation remains pending.
      appAView.unmount()

      const appBView = renderHook(() => useChatWithHistory(installedAppB), {
        wrapper: createWrapper(queryClient),
      })
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))
      await waitFor(() => {
        expect(appBView.result.current.conversationList[0]!.name).toBe('App B Original')
      })
      expect(appBView.result.current.conversationRenaming).toBe(false)

      const onSuccessB = vi.fn()
      act(() => {
        void appBView.result.current.handleRenameConversation('conversation-1', 'App B Renamed', {
          onSuccess: onSuccessB,
        })
      })

      await waitFor(() => {
        expect(mockRenameConversation).toHaveBeenCalledWith(
          AppSourceType.installedApp,
          'installed-app-b',
          'conversation-1',
          'App B Renamed',
        )
        expect(appBView.result.current.conversationList[0]!.name).toBe('App B Renamed')
      })

      await act(async () => {
        pendingRenameB.resolve()
      })
      await waitFor(() => {
        expect(onSuccessB).toHaveBeenCalledTimes(1)
        expect(appBView.result.current.conversationRenaming).toBe(false)
      })

      // Settling app A afterwards (e.g., an error) must not affect app B.
      await act(async () => {
        pendingRenameA.reject(new Error('App A rename failed'))
      })
      expect(onSuccessA).not.toHaveBeenCalled()
      expect(appBView.result.current.conversationList[0]!.name).toBe('App B Renamed')
    })

    it('clears renaming state immediately when switching installedAppInfo props while an earlier rename is pending', async () => {
      const pendingRenameA = createDeferred<void>()
      const installedAppA = createInstalledAppInfo('installed-app-a', 'Installed App A')
      const installedAppB = createInstalledAppInfo('installed-app-b', 'Installed App B')

      mockFetchConversations.mockImplementation(async (_source, targetAppId, _lastId, pinned) => {
        if (pinned) return createConversationData({ data: [] })
        return createConversationData({
          data: [
            createConversationItem({
              id: 'conversation-1',
              name: targetAppId === 'installed-app-a' ? 'App A Original' : 'App B Original',
            }),
          ],
        })
      })
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation
        .mockReturnValueOnce(pendingRenameA.promise)
        .mockResolvedValueOnce(undefined)

      useWebAppStore.setState(initialAppState)
      const queryClient = createQueryClient()
      const { result, rerender } = renderHook(
        ({ app }: { app: InstalledAppResponse }) => useChatWithHistory(app),
        {
          initialProps: { app: installedAppA },
          wrapper: createWrapper(queryClient),
        },
      )
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))

      act(() => {
        void result.current.handleRenameConversation('conversation-1', 'App A Renamed', {
          onSuccess: vi.fn(),
        })
      })
      await waitFor(() => {
        expect(result.current.conversationRenaming).toBe(true)
      })

      rerender({ app: installedAppB })
      await waitFor(() => expect(queryClient.isFetching()).toBe(0))
      expect(result.current.conversationRenaming).toBe(false)

      const onSuccessB = vi.fn()
      await act(async () => {
        await result.current.handleRenameConversation('conversation-1', 'App B Renamed', {
          onSuccess: onSuccessB,
        })
      })
      expect(onSuccessB).toHaveBeenCalledTimes(1)
      expect(result.current.conversationList[0]!.name).toBe('App B Renamed')

      await act(async () => {
        pendingRenameA.reject(new Error('App A rename failed'))
      })
      expect(result.current.conversationList[0]!.name).toBe('App B Renamed')
    })
  })

  describe('Handle feedback', () => {
    it('should call updateFeedback with correct parameters', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockUpdateFeedback.mockResolvedValue(undefined)

      const { result } = await renderWithClient(() => useChatWithHistory())

      const feedback = { rating: 'like' as const, content: 'Great!' }

      // Act
      await act(async () => {
        await result.current.handleFeedback('message-1', feedback)
      })

      // Assert
      expect(mockUpdateFeedback).toHaveBeenCalledWith(
        { messageId: 'message-1', body: { rating: 'like', content: 'Great!' } },
        AppSourceType.webApp,
        'app-1',
      )
    })
  })

  describe('Handle new conversation', () => {
    it('should reset conversation state and show new item in list', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleNewConversation()
      })

      // Assert
      await waitFor(() => {
        expect(result.current.currentConversationId).toBe('')
      })
      expect(result.current.clearChatList).toBe(true)
      expect(result.current.conversationList[0]!.id).toBe('')
      expect(result.current.appPrevChatTree).toEqual([])
    })
  })

  describe('Handle change conversation', () => {
    it('should clear newConversationId when switching to existing conversation', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new' }),
      )

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Set a newConversationId first
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })

      await waitFor(() => {
        expect(result.current.newConversationId).toBe('conversation-new')
      })

      // Act
      act(() => {
        result.current.handleChangeConversation('conversation-1')
      })

      // Assert
      await waitFor(() => {
        expect(result.current.newConversationId).toBe('')
      })
      expect(result.current.clearChatList).toBe(false)
    })
  })

  describe('inputsForms', () => {
    const input = { variable: 'input', label: 'Input', required: false }
    it.each([
      ['paragraph', { paragraph: { ...input, default: 'Draft' } }, 'Draft'],
      ['number', { number: { ...input, default: 42 } }, 42],
      ['checkbox', { checkbox: { ...input, default: false } }, false],
      ['select', { select: { ...input, default: 'a', options: ['a', 'b'] } }, 'a'],
      ['file-list', { 'file-list': input }, undefined],
      ['file', { file: input }, undefined],
      ['json_object', { json_object: input }, undefined],
      ['text-input', { 'text-input': { ...input, default: 'Name' } }, 'Name'],
    ] satisfies Array<[string, ChatConfig['user_input_form'][number], unknown]>)(
      'preserves %s schema and seeds its default into new chat inputs',
      async (type, form, defaultValue) => {
        initialAppState.appParams = createChatConfig({ user_input_form: [form] })
        const { result } = await renderWithClient(() => useChatWithHistory())
        await waitFor(() => {
          expect(result.current.inputsForms).toEqual([{ ...Object.values(form)[0], type }])
          expect(result.current.newConversationInputs).toEqual({ input: defaultValue ?? null })
        })
      },
    )

    it('should skip items with external_data_tool set', async () => {
      // Arrange
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            external_data_tool: {
              variable: 'text_var',
              label: 'Text',
              required: true,
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.inputsForms).toHaveLength(0)
      })
    })
  })

  describe('handleStartChat', () => {
    it('should invoke callback and show new conversation item when inputs are valid', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())
      const callback = vi.fn()

      // Act
      act(() => {
        result.current.handleStartChat(callback)
      })

      // Assert
      expect(callback).toHaveBeenCalledTimes(1)
    })

    it('should not invoke callback when required text input is missing', async () => {
      // Arrange
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            'text-input': {
              variable: 'required_var',
              label: 'Required Field',
              required: true,
              max_length: 50,
              default: '',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())
      const callback = vi.fn()

      // Act (inputs are empty, required field not filled)
      act(() => {
        result.current.handleStartChat(callback)
      })

      // Assert
      expect(callback).not.toHaveBeenCalled()
    })

    it('should invoke callback when a required number input is zero', async () => {
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            number: {
              variable: 'required_number',
              label: 'Required Number',
              required: true,
              default: 0,
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.newConversationInputsRef.current.required_number).toBe(0)
      })
      const callback = vi.fn()

      act(() => {
        result.current.handleStartChat(callback)
      })

      expect(callback).toHaveBeenCalledTimes(1)
    })

    it('should invoke callback when allInputsHidden is true regardless of required fields', async () => {
      // Arrange
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            'text-input': {
              variable: 'hidden_var',
              label: 'Hidden',
              required: true,
              hide: true,
              max_length: 50,
              default: '',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())
      const callback = vi.fn()

      // Assert allInputsHidden is true
      await waitFor(() => {
        expect(result.current.allInputsHidden).toBe(true)
      })

      // Act
      act(() => {
        result.current.handleStartChat(callback)
      })

      // Assert
      expect(callback).toHaveBeenCalledTimes(1)
    })
  })

  describe('installedApp mode', () => {
    it('should use installedApp source type and derive appData from installedAppInfo', async () => {
      // Arrange
      const installedAppInfo: InstalledAppResponse = {
        id: 'installed-app-id',
        app_owner_tenant_id: 'tenant-id',
        editable: true,
        is_pinned: false,
        last_used_at: null,
        app: {
          id: 'app-id',
          name: 'Installed App',
          description: 'Installed app description',
          mode: 'chat',
          icon_type: 'emoji',
          icon: '🤖',
          icon_background: '#fff',
          icon_url: null,
          use_icon_as_answer_icon: false,
        },
      }
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory(installedAppInfo))

      // Assert
      expect(result.current.isInstalledApp).toBe(true)
      expect(result.current.appId).toBe('installed-app-id')
      expect(result.current.appData?.site.title).toBe('Installed App')
      expect(mockFetchConversations).toHaveBeenCalledWith(
        AppSourceType.installedApp,
        'installed-app-id',
        undefined,
        false,
        100,
      )
    })
  })

  describe('appPrevChatTree', () => {
    it('should build appPrevChatTree from fetched chat messages', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1' })],
      })
      const chatListData = {
        data: [
          {
            id: 'msg-1',
            query: 'Hello',
            answer: 'Hi there',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            inputs: {},
            status: 'normal',
            extra_contents: [],
          },
        ],
      }
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue(chatListData)

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      await waitFor(() => {
        expect(result.current.appPrevChatTree).toEqual([
          expect.objectContaining({
            id: 'question-msg-1',
            content: 'Hello',
            isAnswer: false,
            children: [
              expect.objectContaining({
                id: 'msg-1',
                content: 'Hi there',
                isAnswer: true,
                parentMessageId: 'question-msg-1',
              }),
            ],
          }),
        ])
      })
    })

    it('should build tree for paused message with human_input extra_content', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1' })],
      })
      const chatListData = {
        data: [
          {
            id: 'msg-paused',
            query: 'Paused query',
            answer: 'Awaiting input',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            inputs: {},
            status: 'paused',
            extra_contents: [
              {
                type: 'human_input',
                submitted: false,
                form_definition: createHumanInputFormFixture(),
                workflow_run_id: 'wf-run-1',
              },
            ],
          },
        ],
      }
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue(chatListData)

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.appPrevChatTree.length).toBeGreaterThan(0)
      })

      const answerNode = result.current.appPrevChatTree[0]?.children?.[0]
      expect(answerNode?.humanInputFormDataList).toHaveLength(1)
      expect(answerNode?.workflow_run_id).toBe('wf-run-1')
    })

    it('preserves distinct legacy submissions without form definitions', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1' })],
      })
      const chatListData = {
        data: [
          {
            id: 'msg-normal',
            query: 'Normal query',
            answer: 'Answer',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            inputs: {},
            status: 'normal',
            extra_contents: [
              {
                type: 'human_input',
                submitted: true,
                form_submission_data: {
                  node_id: 'human-input',
                  node_title: 'Approval',
                  rendered_content: 'First approval',
                  action_id: 'approve',
                  action_text: 'Approve',
                },
              },
              {
                type: 'human_input',
                submitted: true,
                form_submission_data: {
                  node_id: 'human-input',
                  node_title: 'Approval',
                  rendered_content: 'Second approval',
                  action_id: 'approve',
                  action_text: 'Approve',
                },
              },
            ],
          },
        ],
      }
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue(chatListData)

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.appPrevChatTree.length).toBeGreaterThan(0)
      })

      const answerNode = result.current.appPrevChatTree[0]?.children?.[0]
      const forms = answerNode!.humanInputFilledFormDataList!
      expect(forms.map((form) => form.rendered_content)).toEqual([
        'First approval',
        'Second approval',
      ])
      expect(forms[0]!.form_id).not.toBe(forms[1]!.form_id)
    })

    it('restores distinct same-Tool forms without removing the unsubmitted sibling', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      const first = {
        form_id: 'first',
        node_id: 'tool',
        node_title: 'Tool',
        form_content: 'First approval',
        inputs: [],
        actions: [],
        form_token: 'first-token',
        display_in_ui: true,
        resolved_default_values: {},
        expiration_time: 100,
      }
      const second = {
        ...first,
        form_id: 'second',
        form_content: 'Second approval',
        form_token: 'second-token',
      }
      const filled = {
        node_id: 'tool',
        node_title: 'Tool',
        rendered_content: 'Approved',
        action_id: 'approve',
        action_text: 'Approve',
      }
      mockFetchChatList.mockResolvedValue({
        data: [
          {
            id: 'message',
            query: 'Approve both requests',
            answer: '',
            message_files: [],
            status: 'paused',
            extra_contents: [
              {
                type: 'human_input',
                submitted: false,
                workflow_run_id: 'run',
                form_definition: first,
              },
              {
                type: 'human_input',
                submitted: true,
                workflow_run_id: 'run',
                form_definition: second,
                form_submission_data: filled,
              },
            ],
          },
        ],
      })
      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        const answer = result.current.appPrevChatTree[0]?.children?.[0]
        expect(answer?.humanInputFormDataList).toEqual([first])
        expect(answer?.humanInputFilledFormDataList).toEqual([
          { ...filled, form_id: 'second', form_content: 'Second approval', inputs: [] },
        ])
      })
    })

    it('marks answers the server recorded as failed with their reason', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      mockFetchChatList.mockResolvedValue({
        data: [
          {
            id: 'failed',
            query: 'Translate',
            answer: '',
            message_files: [],
            status: 'error',
            error: 'Provider is not installed.',
          },
          {
            id: 'answered',
            parent_message_id: 'failed',
            query: 'Again',
            answer: 'Bonjour',
            message_files: [],
            status: 'normal',
            error: null,
          },
        ],
      })
      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        const failed = result.current.appPrevChatTree[0]?.children?.[0]
        expect(failed).toMatchObject({
          id: 'failed',
          isError: true,
          errorMessage: 'Provider is not installed.',
        })
        const answered = failed?.children?.[0]?.children?.[0]
        expect(answered?.id).toBe('answered')
        expect(answered?.isError).toBeUndefined()
      })
    })

    it('retains confirmed stopped calls and the partial answer on reopening an Agent conversation', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      const recorded = {
        target_kind: 'dify',
        created_at: '2026-12-18T02:55:37Z',
        reply_state: 'received',
      }
      const call = {
        ...recorded,
        call_id: 'recorded-call',
        target_id: 'analyst',
        target_name: 'Stock checker',
        target_icon: { icon_type: 'emoji', icon: '📦', icon_background: '#FFEDD5' },
        status: 'stopped',
        status_details: { lifecycle_status: 'stopped' },
        status_message: 'Stopped because the parent run ended.',
        output: 'Partial result',
      }
      const gap = {
        reason: 'parent_input_unavailable',
        missing_input: 'Delivery address',
        completed_work: 'Confirmed stock',
        artifacts: [],
      }
      const shipping = {
        ...recorded,
        call_id: 'shipping-call',
        target_id: 'courier',
        target_name: 'Shipping assistant',
        target_icon: { icon_type: 'emoji', icon: '🚚', icon_background: '#D8E9FC' },
        status: 'succeeded',
        status_details: { lifecycle_status: 'succeeded' },
        input_gap: gap,
        output: JSON.stringify(gap),
      }
      mockFetchChatList.mockResolvedValue({
        data: [
          {
            id: 'answer',
            query: 'Research',
            answer: 'Partial answer',
            status: 'stopped',
            message_files: [],
            agent_calls: [call, shipping],
          },
        ],
      })
      const { result } = await renderWithClient(() =>
        useChatWithHistory(undefined, { isNewAgent: true }),
      )
      await waitFor(() => {
        expect(result.current.appPrevChatTree[0]?.children?.[0]).toMatchObject({
          content: 'Partial answer',
          agent_calls: [call, shipping],
        })
      })
    })

    it('keeps the generic reason for failed Agent answers in history', async () => {
      mockFetchConversations.mockResolvedValue(
        createConversationData({ data: [createConversationItem({ id: 'conversation-1' })] }),
      )
      mockFetchChatList.mockResolvedValue({
        data: [
          {
            id: 'failed',
            query: 'Translate',
            answer: '',
            message_files: [],
            status: 'error',
            error: 'SECRET provider detail',
          },
        ],
      })
      const { result } = await renderWithClient(() =>
        useChatWithHistory(undefined, { isNewAgent: true }),
      )

      await waitFor(() => {
        const failed = result.current.appPrevChatTree[0]?.children?.[0]
        expect(failed).toMatchObject({ id: 'failed', isError: true })
        expect(failed?.errorMessage).toBeUndefined()
      })
    })

    it('should parse human input payloads regardless of message status', async () => {
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1' })],
      })
      const chatListData = {
        data: [
          {
            id: 'msg-status-agnostic',
            query: 'Needs review',
            answer: 'Pending follow-up',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            inputs: {},
            status: 'error',
            extra_contents: [
              {
                type: 'human_input',
                submitted: true,
                form_definition: {
                  form_id: 'form-1',
                  node_id: 'node-1',
                  node_title: 'Human Input',
                  form_content: '{{#$output.summary#}}',
                  inputs: [],
                  actions: [],
                  form_token: 'token-1',
                  resolved_default_values: {},
                  display_in_ui: true,
                  expiration_time: 0,
                },
                workflow_run_id: 'wf-run-status-agnostic',
                form_submission_data: {
                  node_id: 'node-1',
                  node_title: 'Human Input',
                  rendered_content: 'Submitted summary',
                  action_id: 'submit',
                  action_text: 'Submit',
                  submitted_data: {
                    summary: 'approved',
                  },
                },
              },
            ],
          },
        ],
      }
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue(chatListData)

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.appPrevChatTree.length).toBeGreaterThan(0)
      })

      const answerNode = result.current.appPrevChatTree[0]?.children?.[0]
      expect(answerNode?.humanInputFormDataList).toHaveLength(0)
      expect(answerNode?.humanInputFilledFormDataList).toHaveLength(1)
      expect(answerNode?.humanInputFilledFormDataList?.[0]?.form_content).toBe(
        '{{#$output.summary#}}',
      )
      expect(answerNode?.humanInputFilledFormDataList?.[0]?.inputs).toEqual([])
      expect(answerNode?.workflow_run_id).toBe('wf-run-status-agnostic')
    })

    it('should return empty appPrevChatTree when there is no currentConversationId', async () => {
      // Arrange
      localStorage.removeItem(CONVERSATION_ID_INFO) // clear so no conversation selected
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      expect(result.current.appPrevChatTree).toEqual([])
    })
  })

  describe('currentConversationItem from pinned list', () => {
    it('should find currentConversationItem from pinnedConversationList when not in conversationList', async () => {
      // Arrange: set current ID to pinned-1
      localStorage.removeItem(CONVERSATION_ID_INFO)
      setConversationIdInfo('app-1', 'pinned-1')

      const pinnedData = createConversationData({
        data: [createConversationItem({ id: 'pinned-1', name: 'Pinned Convo' })],
      })
      const listData = createConversationData({
        data: [createConversationItem({ id: 'other-1', name: 'Other' })],
      })
      mockFetchConversations.mockImplementation(async (_appSourceType, _appId, _lastId, pinned) => {
        return pinned ? pinnedData : listData
      })
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      await waitFor(() => {
        expect(result.current.currentConversationItem?.id).toBe('pinned-1')
      })
    })
  })

  describe('handleSidebarCollapse without appId', () => {
    it('should not update state when appId is absent', async () => {
      // Arrange
      initialAppState.appInfo = null // no app_id -> no appId
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())
      const initialState = result.current.sidebarCollapseState

      // Act
      act(() => {
        result.current.handleSidebarCollapse(true)
      })

      // Assert: state unchanged since appId is absent
      expect(result.current.sidebarCollapseState).toBe(initialState)
    })
  })

  describe('handleConversationIdInfoChange with legacy string prevValue', () => {
    it('should treat existing string value as empty object', async () => {
      // Arrange: store a string value instead of an object (legacy format)
      const legacyValue = JSON.stringify({ 'app-1': 'legacy-string-id' })
      localStorage.setItem(CONVERSATION_ID_INFO, legacyValue)
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleConversationIdInfoChange('new-conversation')
      })

      // Assert: stored correctly without crash
      await waitFor(() => {
        const stored = localStorage.getItem(CONVERSATION_ID_INFO)
        const parsed = stored ? JSON.parse(stored) : {}
        expect(parsed['app-1']).toEqual({ 'user-1': 'new-conversation' })
      })
    })
  })

  describe('inputsForms value truncation', () => {
    it('should truncate paragraph value that exceeds max_length', async () => {
      // URL text values are bounded by the configured input length.
      setInputUrl({ para_var: 'toolong_value_over_5' })

      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            paragraph: {
              variable: 'para_var',
              label: 'Para',
              required: false,
              max_length: 5,
              default: '',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        const form = result.current.inputsForms[0]
        // default should be the truncated value
        expect(form.default).toBe('toolo')
        expect(result.current.newConversationInputs.para_var).toBe('toolo')
      })
    })

    it('should truncate text-input value that exceeds max_length', async () => {
      // Arrange
      setInputUrl({
        text_var: 'exceeds_max_length_value',
      })

      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            'text-input': {
              variable: 'text_var',
              label: 'Text',
              required: false,
              max_length: 7,
              default: '',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        const form = result.current.inputsForms[0]
        expect(form.default).toBe('exceeds')
        expect(result.current.newConversationInputs.text_var).toBe('exceeds')
      })
    })
  })

  describe('handleNewConversation with inputsForms', () => {
    it('should reset new conversation inputs to form defaults', async () => {
      // Arrange
      setConversationIdInfo('app-1', '')
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            'text-input': {
              variable: 'my_var',
              label: 'My Var',
              required: false,
              max_length: 50,
              default: 'default_val',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Manually change inputs to something else
      act(() => {
        result.current.handleNewConversationInputsChange({ my_var: 'changed' })
      })

      expect(result.current.newConversationInputs).toEqual({ my_var: 'changed' })
      expect(result.current.newConversationInputsRef.current).toEqual({ my_var: 'changed' })
      // Act
      act(() => {
        result.current.handleNewConversation()
      })

      // Assert: inputs reset to form defaults
      await waitFor(() => {
        expect(result.current.newConversationInputs.my_var).toBe('default_val')
      })
      expect(result.current.currentConversationId).toBe('')
    })
  })

  describe('inputsForms select option matching', () => {
    it('should use select default when initInput value is not in options', async () => {
      // Arrange
      setInputUrl({ sel_var: 'not_an_option' })

      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            select: {
              variable: 'sel_var',
              label: 'Select',
              required: false,
              options: ['a', 'b'],
              default: 'a',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        const form = result.current.inputsForms[0]
        // not_an_option is not in options, so falls back to select.default
        expect(form.default).toBe('a')
      })
    })

    it('should use initInput value for select when it IS in options', async () => {
      // Arrange
      setInputUrl({ sel_var: 'b' })

      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            select: {
              variable: 'sel_var',
              label: 'Select',
              required: false,
              options: ['a', 'b'],
              default: 'a',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        const form = result.current.inputsForms[0]
        // 'b' is in options so it's used as default
        expect(form.default).toBe('b')
      })
    })
  })

  describe('inputsForms number with initInputs', () => {
    it('should use converted number from initInputs', async () => {
      // Arrange
      setInputUrl({ num_var: '99' })

      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            number: {
              variable: 'num_var',
              label: 'Number',
              required: false,
              default: 0,
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        const form = result.current.inputsForms[0]
        expect(form.default).toBe(99)
      })
    })
  })

  describe('inputsForms number numeric zero', () => {
    it('should preserve zero from URL params and seed it into new conversation inputs', async () => {
      setInputUrl({ num_var: '0' })

      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            number: {
              variable: 'num_var',
              label: 'Number',
              required: false,
              default: 10,
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      await waitFor(() => {
        expect(result.current.inputsForms[0].default).toBe(0)
        expect(result.current.newConversationInputsRef.current.num_var).toBe(0)
      })
    })
  })

  describe('file input readiness', () => {
    async function startChatWithFileValue(type: 'file' | 'file-list', value: unknown) {
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          type === 'file-list'
            ? { 'file-list': { variable: 'upload', label: 'Upload', required: true } }
            : { file: { variable: 'upload', label: 'Upload', required: true } },
        ],
      })
      const { result } = await renderWithClient(() => useChatWithHistory())
      const callback = vi.fn()
      act(() => {
        result.current.handleNewConversationInputsChange({ upload: value })
        result.current.handleStartChat(callback)
      })
      return { result, callback }
    }

    it.each([
      ['file-list', []],
      ['file-list', [{ transferMethod: 'local_file', uploadedId: null }]],
      ['file', { transferMethod: 'local_file', uploadedId: null }],
    ] as const)('blocks starting chat for unready %s value %j', async (type, value) => {
      const { result, callback } = await startChatWithFileValue(type, value)
      expect(callback).not.toHaveBeenCalled()
      expect(result.current.conversationList.every((item) => item.id !== '')).toBe(true)
    })

    it.each([
      ['file-list', [{ transferMethod: 'local_file', uploadedId: 'uploaded-1' }]],
      ['file', { transferMethod: 'local_file', uploadedId: 'uploaded-1' }],
      ['file', { transferMethod: 'remote_url', url: 'https://example.com/file.txt' }],
    ] as const)('starts chat for ready %s value %j', async (type, value) => {
      const { result, callback } = await startChatWithFileValue(type, value)
      expect(callback).toHaveBeenCalledOnce()
      expect(result.current.conversationList[0]!.id).toBe('')
    })
  })

  describe('appPrevChatTree formatting branches', () => {
    it('should handle mixed message statuses, optional message_files, and mapped agent thought files', async () => {
      // Arrange
      const listData = createConversationData({
        data: [createConversationItem({ id: 'conversation-1' })],
      })
      mockFetchConversations.mockResolvedValue(listData)
      mockFetchChatList.mockResolvedValue({
        data: [
          {
            id: 'msg-files',
            query: 'Question with files',
            answer: 'Answer with files',
            answer_tokens: 10,
            message_tokens: 5,
            provider_response_latency: 66,
            message_files: [
              {
                id: 'file-user-1',
                belongs_to: 'user',
                type: 'custom',
                filename: 'input.txt',
                mime_type: 'text/plain',
                transfer_method: 'local_file',
                upload_file_id: 'upload-user-1',
                size: 10,
                url: 'https://example.com/input.txt',
              },
              {
                id: 'file-assistant-1',
                belongs_to: 'assistant',
                type: 'custom',
                filename: 'output.txt',
                mime_type: 'text/plain',
                transfer_method: 'local_file',
                upload_file_id: 'upload-assistant-1',
                size: 20,
                url: 'https://example.com/output.txt',
              },
            ],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: [
              {
                id: 'thought-1',
                tool: 'tool-1',
                thought: 'thinking',
                tool_input: 'input',
                message_id: 'msg-files',
                conversation_id: 'conversation-1',
                observation: 'done',
                position: 1,
                files: ['file-assistant-1'],
              },
            ],
            parent_message_id: null,
            inputs: {},
            status: 'normal',
            extra_contents: [
              { type: 'human_input', submitted: false },
              {
                type: 'human_input',
                submitted: true,
                form_submission_data: {
                  node_id: 'human-input-1',
                  node_title: 'Human Input',
                  rendered_content: 'Approved',
                  action_id: 'approve',
                  action_text: 'Approve',
                },
              },
            ],
          },
          {
            id: 'msg-paused-branch',
            query: 'Question paused',
            answer: 'Answer paused',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            inputs: {},
            status: 'paused',
            extra_contents: [
              {
                type: 'human_input',
                submitted: false,
                form_definition: createHumanInputFormFixture(),
                workflow_run_id: 'wf-run-branch',
              },
              { type: 'human_input', submitted: true },
            ],
          },
          {
            id: 'msg-unknown-status',
            query: 'Question unknown',
            answer: 'Answer unknown',
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            status: 'error',
            extra_contents: [],
          },
        ],
      })

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      await waitFor(() => {
        expect(result.current.appPrevChatTree.length).toBeGreaterThan(0)
      })
      const messageWithFiles = result.current.appPrevChatTree.find(
        (item) => item.id === 'question-msg-files',
      )
      expect(messageWithFiles?.message_files).toHaveLength(1)
      expect(messageWithFiles?.children?.[0]?.message_files).toHaveLength(1)
      expect(messageWithFiles?.children?.[0]?.agent_thoughts?.[0]?.message_files).toHaveLength(1)

      const normalAnswerNode = messageWithFiles?.children?.[0]
      expect(normalAnswerNode?.more).toEqual({
        time: '',
        tokens: 15,
        latency: '66.00',
        tokens_per_second: '0.15',
      })
      const pausedAnswerNode = result.current.appPrevChatTree.find(
        (item) => item.id === 'question-msg-paused-branch',
      )?.children?.[0]

      expect(normalAnswerNode?.humanInputFilledFormDataList).toHaveLength(1)
      expect(normalAnswerNode?.humanInputFormDataList).toHaveLength(0)
      expect(pausedAnswerNode?.humanInputFormDataList).toHaveLength(1)
      expect(pausedAnswerNode?.humanInputFilledFormDataList).toHaveLength(0)
      expect(pausedAnswerNode?.workflow_run_id).toBe('wf-run-branch')
    })
  })

  describe('newConversation merge replace path', () => {
    it('should replace an existing conversation when generated conversation id already exists', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(
        createConversationData({
          data: [createConversationItem({ id: 'conversation-new', name: 'Old Name' })],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockResolvedValue(
        createConversationItem({ id: 'conversation-new', name: 'Updated Name' }),
      )

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })

      // Assert
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Updated Name')
      })
    })
  })

  describe('handleConversationIdInfoChange fallback branches', () => {
    it('should no-op when appId is absent', async () => {
      // Arrange
      initialAppState.appInfo = null
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      const original = localStorage.getItem(CONVERSATION_ID_INFO)

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleConversationIdInfoChange('unused-conversation-id')
      })

      // Assert
      expect(localStorage.getItem(CONVERSATION_ID_INFO)).toBe(original)
    })

    it('should use the site EndUser when the URL user id is missing', async () => {
      // Arrange
      window.history.replaceState({}, '', '/')
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })

      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleConversationIdInfoChange('conversation-default-user')
      })

      // Assert
      await waitFor(() => {
        const stored = localStorage.getItem(CONVERSATION_ID_INFO)
        const parsed = stored ? JSON.parse(stored) : {}
        expect(parsed['app-1']?.['user-1']).toBe('conversation-default-user')
      })
    })
  })

  describe('currentConversationLatestInputs fallback paths', () => {
    it('should fall back to {} when latest chat message has no inputs', async () => {
      // Arrange
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({
        data: [
          {
            id: 'msg-no-inputs',
            query: 'Q',
            answer: 'A',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            status: 'normal',
            extra_contents: [],
          },
        ],
      })

      // Act
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Assert
      await waitFor(() => {
        expect(result.current.currentConversationInputs).toEqual({})
      })
    })
  })

  describe('handleNewConversation default normalization', () => {
    it('should assign null for input defaults that are empty strings', async () => {
      // Arrange
      initialAppState.appParams = createChatConfig({
        user_input_form: [
          {
            'text-input': {
              variable: 'empty_default_var',
              label: 'Empty default',
              required: false,
              max_length: 50,
              default: '',
            },
          },
        ],
      })
      mockFetchConversations.mockResolvedValue(createConversationData())
      mockFetchChatList.mockResolvedValue({ data: [] })
      const { result } = await renderWithClient(() => useChatWithHistory())

      // Act
      act(() => {
        result.current.handleNewConversation()
      })

      // Assert
      await waitFor(() => {
        expect(result.current.newConversationInputs.empty_default_var).toBeNull()
      })
    })
  })

  describe('Optimistic pin, unpin, and rename updates', () => {
    it('optimistically pins immediately before resolution and rolls back on failure', async () => {
      const pendingPin = createDeferred<void>()
      mockFetchConversations.mockImplementation(async (_isInstalledApp, _appId, _lastId, pinned) =>
        createConversationData({
          data: [createConversationItem({ id: pinned ? 'pinned-1' : 'conversation-1' })],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'pinned-1',
          'conversation-1',
        ])
        expect(result.current.conversationList).toEqual([])
      })

      await act(async () => {
        pendingPin.reject(new Error('Pin failed'))
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })
      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
    })

    it('optimistically unpins immediately before resolution and rolls back on failure', async () => {
      const pendingUnpin = createDeferred<void>()
      mockFetchConversations.mockImplementation(async (_isInstalledApp, _appId, _lastId, pinned) =>
        createConversationData({
          data: [createConversationItem({ id: pinned ? 'pinned-1' : 'conversation-1' })],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockUnpinConversation.mockReturnValueOnce(pendingUnpin.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      act(() => {
        void result.current.handleUnpinConversation('pinned-1')
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'pinned-1',
          'conversation-1',
        ])
      })

      await act(async () => {
        pendingUnpin.reject(new Error('Unpin failed'))
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })
      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
    })

    it('optimistically renames before resolution and rolls back on failure', async () => {
      const pendingRename = createDeferred<void>()
      mockFetchConversations.mockResolvedValue(
        createConversationData({
          data: [createConversationItem({ id: 'conversation-1', name: 'Original Name' })],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)
      const onSuccess = vi.fn()

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => expect(result.current.conversationList).toHaveLength(1))

      act(() => {
        void result.current.handleRenameConversation('conversation-1', 'Optimistic Name', {
          onSuccess,
        })
      })

      await waitFor(() => {
        expect(result.current.conversationRenaming).toBe(true)
        expect(result.current.conversationList[0]!.name).toBe('Optimistic Name')
      })
      expect(onSuccess).not.toHaveBeenCalled()

      await act(async () => {
        pendingRename.reject(new Error('Rename failed'))
      })

      await waitFor(() => {
        expect(result.current.conversationRenaming).toBe(false)
        expect(result.current.conversationList[0]!.name).toBe('Original Name')
      })
      expect(onSuccess).not.toHaveBeenCalled()
      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
    })

    it('ignores superseded pin failure when an immediate unpin follows', async () => {
      const pendingPin = createDeferred<void>()
      const pendingUnpin = createDeferred<void>()
      mockFetchConversations.mockImplementation(async (_isInstalledApp, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [createConversationItem({ id: 'conversation-1' })],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockUnpinConversation.mockReturnValueOnce(pendingUnpin.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ])
      })

      act(() => {
        void result.current.handleUnpinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      await act(async () => {
        pendingPin.reject(new Error('Late pin error'))
      })

      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
      expect(result.current.pinnedConversationList).toEqual([])
      expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])

      await act(async () => {
        pendingUnpin.resolve()
      })
    })

    it('defers shared-list refetch when pin settles while another conversation rename is pending', async () => {
      const pendingPin = createDeferred<void>()
      const pendingRename = createDeferred<void>()
      const convA = createConversationItem({ id: 'conv-a', name: 'Conv A' })
      const convB = createConversationItem({ id: 'conv-b', name: 'Conv B' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [convA, convB],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-a', 'conv-b'])
      })

      act(() => {
        void result.current.handlePinConversation('conv-a')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['conv-a'])
      })

      act(() => {
        void result.current.handleRenameConversation('conv-b', 'Conv B New', { onSuccess: vi.fn() })
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Conv B New')
      })

      // Pin A settles while Rename B is still pending: shared-list refetch waits so B keeps its optimistic title.
      mockFetchConversations.mockClear()
      await act(async () => {
        pendingPin.resolve()
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
      expect(result.current.conversationList).toEqual([
        expect.objectContaining({ id: 'conv-b', name: 'Conv B New' }),
      ])

      const renamedConvB = createConversationItem({ id: 'conv-b', name: 'Conv B New' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [convA] : [renamedConvB],
        }),
      )
      await act(async () => {
        pendingRename.resolve()
      })

      await waitFor(() => {
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          true,
          100,
        )
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          false,
          100,
        )
      })
      expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['conv-a'])
      expect(result.current.conversationList).toEqual([
        expect.objectContaining({ id: 'conv-b', name: 'Conv B New' }),
      ])
    })

    it('cancels an in-flight external list refetch and keeps the new name when rename settles', async () => {
      const pendingRename = createDeferred<void>()
      const staleRefetch = createDeferred<AppConversationData>()
      const convB = createConversationItem({ id: 'conv-b', name: 'Conv B' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [convB],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)

      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-b'])
      })

      act(() => {
        void result.current.handleRenameConversation('conv-b', 'Conv B New', { onSuccess: vi.fn() })
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Conv B New')
      })

      mockFetchConversations.mockClear()
      let returnedStaleRefetch = false
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) => {
        if (pinned) return createConversationData({ data: [] })
        if (!returnedStaleRefetch) {
          returnedStaleRefetch = true
          return staleRefetch.promise
        }
        return createConversationData({
          data: [createConversationItem({ id: 'conv-b', name: 'Conv B New' })],
        })
      })
      act(() => {
        void queryClient.invalidateQueries({ queryKey: shareQueryKeys.conversations })
      })
      await waitFor(() => {
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          false,
          100,
        )
      })

      await act(async () => {
        pendingRename.resolve()
      })
      await act(async () => {
        staleRefetch.resolve(createConversationData({ data: [convB] }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      await waitFor(() => {
        expect(result.current.conversationList).toEqual([
          expect.objectContaining({ id: 'conv-b', name: 'Conv B New' }),
        ])
      })
    })

    it('reconciles sidebar to server pinned state when overlapping unpin settles before delayed pin', async () => {
      const pendingPin = createDeferred<void>()
      const pendingUnpin = createDeferred<void>()
      const conv = createConversationItem({ id: 'conversation-1', name: 'Conv 1' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [conv],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockUnpinConversation.mockReturnValueOnce(pendingUnpin.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ])
      })

      act(() => {
        void result.current.handleUnpinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      // Delayed Pin lands last on the server, so the server ends up with conversation-1 pinned.
      mockFetchConversations.mockClear()
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [conv] : [],
        }),
      )

      await act(async () => {
        pendingUnpin.resolve()
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()

      await act(async () => {
        pendingPin.resolve()
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ])
        expect(result.current.conversationList).toEqual([])
      })
      expect(mockFetchConversations).toHaveBeenCalledWith(
        AppSourceType.webApp,
        'app-1',
        undefined,
        true,
        100,
      )
      expect(mockFetchConversations).toHaveBeenCalledWith(
        AppSourceType.webApp,
        'app-1',
        undefined,
        false,
        100,
      )
    })

    async function setupOverlappingPinAndUnpin() {
      const pendingPin = createDeferred<void>()
      const pendingUnpin = createDeferred<void>()
      const otherConv = createConversationItem({ id: 'conversation-0', name: 'Conv 0' })
      const targetConv = createConversationItem({ id: 'conversation-1', name: 'Conv 1' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [otherConv, targetConv],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockUnpinConversation.mockReturnValueOnce(pendingUnpin.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conversation-0',
          'conversation-1',
        ])
      })

      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-0'])
      })

      act(() => {
        void result.current.handleUnpinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
          'conversation-0',
        ])
      })

      mockFetchConversations.mockClear()
      return { result, pendingPin, pendingUnpin }
    }

    async function expectPinAndUnpinReconciled(result: {
      current: ReturnType<typeof useChatWithHistory>
    }) {
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conversation-0',
          'conversation-1',
        ])
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          true,
          100,
        )
        expect(mockFetchConversations).toHaveBeenCalledWith(
          AppSourceType.webApp,
          'app-1',
          undefined,
          false,
          100,
        )
      })
    }

    it('restores committed unpinned state and reconciles when overlapping pin and unpin both fail (pin-first)', async () => {
      const { result, pendingPin, pendingUnpin } = await setupOverlappingPinAndUnpin()

      await act(async () => {
        pendingPin.reject(new Error('Pin failed'))
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
      expect(result.current.pinnedConversationList).toEqual([])

      await act(async () => {
        pendingUnpin.reject(new Error('Unpin failed'))
      })
      await expectPinAndUnpinReconciled(result)
    })

    it('restores committed unpinned state and reconciles when overlapping pin and unpin both fail (unpin-first)', async () => {
      const { result, pendingPin, pendingUnpin } = await setupOverlappingPinAndUnpin()

      await act(async () => {
        pendingUnpin.reject(new Error('Unpin failed'))
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ])
      })

      await act(async () => {
        pendingPin.reject(new Error('Pin failed'))
      })
      await expectPinAndUnpinReconciled(result)
    })

    it('does not resurrect a deleted conversation when an in-flight pin or unpin fails after deletion', async () => {
      const pendingPin = createDeferred<void>()
      const pendingUnpin = createDeferred<void>()
      const conv1 = createConversationItem({ id: 'conversation-1', name: 'Conv 1' })
      const pinnedConv = createConversationItem({ id: 'pinned-1', name: 'Pinned 1' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [pinnedConv] : [conv1],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockUnpinConversation.mockReturnValueOnce(pendingUnpin.promise)
      mockDelConversation.mockResolvedValue(undefined)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conversation-1'])
      })

      // Case 1: pin pending -> delete succeeds -> pin fails.
      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'pinned-1',
          'conversation-1',
        ])
      })

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [pinnedConv] : [],
        }),
      )
      const onDeletePinTarget = vi.fn()
      await act(async () => {
        await result.current.handleDeleteConversation('conversation-1', {
          onSuccess: onDeletePinTarget,
        })
      })
      expect(onDeletePinTarget).toHaveBeenCalledOnce()
      expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
      expect(result.current.conversationList.map(({ id }) => id)).toEqual([''])
      expect(result.current.currentConversationId).toBe('')

      await act(async () => {
        pendingPin.reject(new Error('Pin failed after delete'))
      })
      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
      expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-1'])
      expect(result.current.conversationList.map(({ id }) => id)).toEqual([''])
      expect(result.current.currentConversationId).toBe('')

      // Case 2: unpin pending -> delete non-active pinned conversation succeeds -> unpin fails.
      act(() => {
        void result.current.handleUnpinConversation('pinned-1')
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toContain('pinned-1')
      })

      mockFetchConversations.mockResolvedValue(createConversationData({ data: [] }))
      const onDeleteUnpinTarget = vi.fn()
      await act(async () => {
        await result.current.handleDeleteConversation('pinned-1', {
          onSuccess: onDeleteUnpinTarget,
        })
      })
      expect(onDeleteUnpinTarget).toHaveBeenCalledOnce()
      expect(result.current.pinnedConversationList).toEqual([])
      expect(result.current.conversationList.map(({ id }) => id)).toEqual([''])

      await act(async () => {
        pendingUnpin.reject(new Error('Unpin failed after delete'))
      })
      expect(result.current.pinnedConversationList).toEqual([])
      expect(result.current.conversationList.map(({ id }) => id)).toEqual([''])
    })

    it('restores original name and unpinned position when concurrent pin and rename both fail', async () => {
      const pendingPin = createDeferred<void>()
      const pendingRename = createDeferred<void>()
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [createConversationItem({ id: 'conversation-1', name: 'Original' })],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([
          expect.objectContaining({ id: 'conversation-1', name: 'Original' }),
        ])
      })

      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toHaveLength(1)
      })

      act(() => {
        void result.current.handleRenameConversation('conversation-1', 'Optimistic', {
          onSuccess: vi.fn(),
        })
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList[0]!.name).toBe('Optimistic')
      })

      // Pin fails first: conversation moves back to unpinned while keeping pending optimistic name.
      await act(async () => {
        pendingPin.reject(new Error('Pin failed'))
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList).toEqual([
          expect.objectContaining({ id: 'conversation-1', name: 'Optimistic' }),
        ])
      })

      // Rename then fails: original name is restored even though the item moved back to unpinned.
      await act(async () => {
        pendingRename.reject(new Error('Rename failed'))
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList).toEqual([
          expect.objectContaining({ id: 'conversation-1', name: 'Original' }),
        ])
      })
    })

    it.each(['success', 'error'] as const)(
      'preserves in-flight initial pinned list load when renaming an unpinned conversation (%s)',
      async (outcome) => {
        const pendingPinnedList = createDeferred<AppConversationData>()
        const pendingRename = createDeferred<void>()
        const unpinnedConv = createConversationItem({
          id: 'conversation-1',
          name: 'Original Name',
        })
        const pinnedConv = createConversationItem({ id: 'pinned-1', name: 'Pinned Name' })
        mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
          pinned ? pendingPinnedList.promise : createConversationData({ data: [unpinnedConv] }),
        )
        mockFetchChatList.mockResolvedValue({ data: [] })
        mockRenameConversation.mockReturnValueOnce(pendingRename.promise)

        useWebAppStore.setState(initialAppState)
        const queryClient = createQueryClient()
        const { result } = renderHook(() => useChatWithHistory(), {
          wrapper: createWrapper(queryClient),
        })

        await waitFor(() => {
          expect(result.current.conversationList).toEqual([unpinnedConv])
        })
        expect(result.current.pinnedConversationList).toEqual([])

        const onSuccess = vi.fn()
        act(() => {
          void result.current.handleRenameConversation('conversation-1', 'Updated Name', {
            onSuccess,
          })
        })
        await waitFor(() => {
          expect(result.current.conversationList[0]!.name).toBe('Updated Name')
        })

        await act(async () => {
          if (outcome === 'success') pendingRename.resolve()
          else pendingRename.reject(new Error('Rename failed'))
        })

        await waitFor(() => {
          expect(result.current.conversationRenaming).toBe(false)
        })

        await act(async () => {
          pendingPinnedList.resolve(createConversationData({ data: [pinnedConv] }))
        })

        await waitFor(() => {
          expect(result.current.pinnedConversationList).toEqual([pinnedConv])
        })
        expect(result.current.conversationList[0]!.name).toBe(
          outcome === 'success' ? 'Updated Name' : 'Original Name',
        )
        const pinnedFetches = mockFetchConversations.mock.calls.filter(
          ([, , , pinned]) => pinned === true,
        )
        expect(pinnedFetches).toHaveLength(1)
      },
    )

    it.each(['success', 'error'] as const)(
      'restarts initial pinned list load when pinning an unpinned conversation before pinned list loads (%s)',
      async (outcome) => {
        const initialPinnedList = createDeferred<AppConversationData>()
        const pendingPin = createDeferred<void>()
        const unpinnedConv = createConversationItem({ id: 'conversation-1', name: 'Unpinned' })
        const pinnedConv = createConversationItem({ id: 'pinned-1', name: 'Pinned Name' })
        let serverPinned = false
        let pinnedCallCount = 0
        mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) => {
          if (!pinned) {
            return createConversationData({ data: serverPinned ? [] : [unpinnedConv] })
          }
          pinnedCallCount += 1
          if (pinnedCallCount === 1) return initialPinnedList.promise
          return createConversationData({
            data: serverPinned ? [pinnedConv, unpinnedConv] : [pinnedConv],
          })
        })
        mockFetchChatList.mockResolvedValue({ data: [] })
        mockPinConversation.mockReturnValueOnce(pendingPin.promise)

        useWebAppStore.setState(initialAppState)
        const queryClient = createQueryClient()
        const { result } = renderHook(() => useChatWithHistory(), {
          wrapper: createWrapper(queryClient),
        })

        await waitFor(() => {
          expect(result.current.conversationList).toEqual([unpinnedConv])
        })

        act(() => {
          void result.current.handlePinConversation('conversation-1')
        })

        await waitFor(() => {
          expect(result.current.pinnedConversationList).toEqual([unpinnedConv])
          expect(result.current.conversationList).toEqual([])
        })

        await act(async () => {
          if (outcome === 'success') {
            serverPinned = true
            pendingPin.resolve()
          } else {
            pendingPin.reject(new Error('Pin failed'))
          }
        })

        await waitFor(() => {
          expect(result.current.pinnedConversationList).toEqual(
            outcome === 'success' ? [pinnedConv, unpinnedConv] : [pinnedConv],
          )
          expect(result.current.conversationList).toEqual(
            outcome === 'success' ? [] : [unpinnedConv],
          )
        })
      },
    )

    async function setupTwoPendingPins() {
      const pendingPinA = createDeferred<void>()
      const pendingPinB = createDeferred<void>()
      const convA = createConversationItem({ id: 'conv-a', name: 'Conv A' })
      const convB = createConversationItem({ id: 'conv-b', name: 'Conv B' })
      const convC = createConversationItem({ id: 'conv-c', name: 'Conv C' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [convA, convB, convC],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockImplementation(async (_source, _appId, conversationId) =>
        conversationId === 'conv-a' ? pendingPinA.promise : pendingPinB.promise,
      )

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conv-a',
          'conv-b',
          'conv-c',
        ])
      })

      act(() => {
        void result.current.handlePinConversation('conv-a')
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-b', 'conv-c'])
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['conv-a'])
      })

      act(() => {
        void result.current.handlePinConversation('conv-b')
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-c'])
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conv-a',
          'conv-b',
        ])
      })

      mockFetchConversations.mockClear()
      return { result, pendingPinA, pendingPinB }
    }

    it('restores original unpinned order [A, B, C] when pinning A then B both fail (first-fails-first)', async () => {
      const { result, pendingPinA, pendingPinB } = await setupTwoPendingPins()

      await act(async () => {
        pendingPinA.reject(new Error('Pin A failed'))
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-a', 'conv-c'])
      })
      await act(async () => {
        pendingPinB.reject(new Error('Pin B failed'))
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conv-a',
          'conv-b',
          'conv-c',
        ])
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
    })

    it('restores original unpinned order [A, B, C] when pinning A then B both fail (second-fails-first)', async () => {
      const { result, pendingPinA, pendingPinB } = await setupTwoPendingPins()

      await act(async () => {
        pendingPinB.reject(new Error('Pin B failed'))
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-b', 'conv-c'])
      })
      await act(async () => {
        pendingPinA.reject(new Error('Pin A failed'))
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conv-a',
          'conv-b',
          'conv-c',
        ])
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
    })

    it('restores original unpinned order [A, B, C] when pinning non-adjacent A then C both fail', async () => {
      const pendingPinA = createDeferred<void>()
      const pendingPinC = createDeferred<void>()
      const convA = createConversationItem({ id: 'conv-a', name: 'Conv A' })
      const convB = createConversationItem({ id: 'conv-b', name: 'Conv B' })
      const convC = createConversationItem({ id: 'conv-c', name: 'Conv C' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [] : [convA, convB, convC],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockImplementation(async (_source, _appId, conversationId) =>
        conversationId === 'conv-a' ? pendingPinA.promise : pendingPinC.promise,
      )

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conv-a',
          'conv-b',
          'conv-c',
        ])
      })

      act(() => {
        void result.current.handlePinConversation('conv-a')
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-b', 'conv-c'])
      })

      act(() => {
        void result.current.handlePinConversation('conv-c')
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-b'])
      })

      mockFetchConversations.mockClear()

      await act(async () => {
        pendingPinA.reject(new Error('Pin A failed'))
      })
      await waitFor(() => {
        expect(result.current.conversationList.map(({ id }) => id)).toEqual(['conv-a', 'conv-b'])
      })
      await act(async () => {
        pendingPinC.reject(new Error('Pin C failed'))
      })

      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([])
        expect(result.current.conversationList.map(({ id }) => id)).toEqual([
          'conv-a',
          'conv-b',
          'conv-c',
        ])
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
    })

    it('restores original pinned order [P1, P2, P3] when unpinning P1 then P2 both fail', async () => {
      const pendingUnpin1 = createDeferred<void>()
      const pendingUnpin2 = createDeferred<void>()
      const pinned1 = createConversationItem({ id: 'pinned-1', name: 'Pinned 1' })
      const pinned2 = createConversationItem({ id: 'pinned-2', name: 'Pinned 2' })
      const pinned3 = createConversationItem({ id: 'pinned-3', name: 'Pinned 3' })
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({
          data: pinned ? [pinned1, pinned2, pinned3] : [],
        }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockUnpinConversation.mockImplementation(async (_source, _appId, conversationId) =>
        conversationId === 'pinned-1' ? pendingUnpin1.promise : pendingUnpin2.promise,
      )

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'pinned-1',
          'pinned-2',
          'pinned-3',
        ])
      })

      act(() => {
        void result.current.handleUnpinConversation('pinned-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'pinned-2',
          'pinned-3',
        ])
      })

      act(() => {
        void result.current.handleUnpinConversation('pinned-2')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual(['pinned-3'])
      })

      mockFetchConversations.mockClear()

      await act(async () => {
        pendingUnpin1.reject(new Error('Unpin 1 failed'))
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'pinned-1',
          'pinned-3',
        ])
      })
      await act(async () => {
        pendingUnpin2.reject(new Error('Unpin 2 failed'))
      })

      await waitFor(() => {
        expect(result.current.conversationList).toEqual([])
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'pinned-1',
          'pinned-2',
          'pinned-3',
        ])
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()
    })

    async function setupCancelledPinReloadDuringRename() {
      const initialPinnedList = createDeferred<AppConversationData>()
      const cancelledPinnedReload = createDeferred<AppConversationData>()
      const pendingPin = createDeferred<void>()
      const pendingRename = createDeferred<void>()
      const unpinnedConv = createConversationItem({
        id: 'conversation-1',
        name: 'Original Name',
      })
      const pinnedConv = createConversationItem({ id: 'pinned-1', name: 'Pinned Name' })
      let serverPinned = false
      let serverName = 'Original Name'
      let pinnedCallCount = 0

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) => {
        if (!pinned) {
          return createConversationData({
            data: serverPinned ? [] : [{ ...unpinnedConv, name: serverName }],
          })
        }
        pinnedCallCount += 1
        if (pinnedCallCount === 1) return initialPinnedList.promise
        if (pinnedCallCount === 2) return cancelledPinnedReload.promise
        return createConversationData({
          data: [pinnedConv, { ...unpinnedConv, name: serverName }],
        })
      })
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)

      useWebAppStore.setState(initialAppState)
      const queryClient = createQueryClient()
      const { result } = renderHook(() => useChatWithHistory(), {
        wrapper: createWrapper(queryClient),
      })

      await waitFor(() => {
        expect(result.current.conversationList).toEqual([unpinnedConv])
      })
      expect(pinnedCallCount).toBe(1)

      // Pinning seeds the still-loading pinned list.
      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([unpinnedConv])
        expect(result.current.conversationList).toEqual([])
      })

      // Pin settlement starts the reconciliation reload to recover remaining pinned items.
      await act(async () => {
        serverPinned = true
        pendingPin.resolve()
      })
      await waitFor(() => {
        expect(pinnedCallCount).toBe(2)
      })

      // Renaming before the reload finishes cancels that in-flight read.
      const onSuccess = vi.fn()
      act(() => {
        void result.current.handleRenameConversation('conversation-1', 'Updated Name', {
          onSuccess,
        })
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList[0]!.name).toBe('Updated Name')
      })

      // Settling the cancelled read after cancellation must not overwrite or stop the restart.
      await act(async () => {
        cancelledPinnedReload.resolve(createConversationData({ data: [] }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      return {
        result,
        onSuccess,
        pendingRename,
        pinnedConv,
        unpinnedConv,
        getPinnedCallCount: () => pinnedCallCount,
        setServerName: (name: string) => {
          serverName = name
        },
      }
    }

    it('restarts cancelled pin reconciliation list reload after rename settles (success)', async () => {
      const {
        result,
        onSuccess,
        pendingRename,
        pinnedConv,
        unpinnedConv,
        getPinnedCallCount,
        setServerName,
      } = await setupCancelledPinReloadDuringRename()

      await act(async () => {
        setServerName('Updated Name')
        pendingRename.resolve()
      })

      await waitFor(() => {
        expect(getPinnedCallCount()).toBe(3)
        expect(result.current.pinnedConversationList).toEqual([
          pinnedConv,
          { ...unpinnedConv, name: 'Updated Name' },
        ])
      })
      expect(result.current.conversationList).toEqual([])
      expect(onSuccess).toHaveBeenCalledOnce()
    })

    it('restarts cancelled pin reconciliation list reload after rename settles (error)', async () => {
      const { result, onSuccess, pendingRename, pinnedConv, unpinnedConv, getPinnedCallCount } =
        await setupCancelledPinReloadDuringRename()

      await act(async () => {
        pendingRename.reject(new Error('Rename failed'))
      })

      await waitFor(() => {
        expect(getPinnedCallCount()).toBe(3)
        expect(result.current.pinnedConversationList).toEqual([
          pinnedConv,
          { ...unpinnedConv, name: 'Original Name' },
        ])
      })
      expect(result.current.conversationList).toEqual([])
      expect(onSuccess).not.toHaveBeenCalled()
    })

    it('preserves edited currentConversationInputs across optimistic rename, rollback, and pin updates', async () => {
      const pendingRename = createDeferred<void>()
      const pendingPin = createDeferred<void>()
      let serverPinned = false
      let serverName = 'Original Name'
      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) => {
        const item = createConversationItem({
          id: 'conversation-1',
          name: serverName,
          inputs: { topic: 'server-item-input' },
        })
        const otherItem = createConversationItem({
          id: 'conversation-2',
          name: 'Other Conversation',
          inputs: { topic: 'other-item-input' },
        })
        if (pinned) return createConversationData({ data: serverPinned ? [item] : [] })
        return createConversationData({ data: serverPinned ? [otherItem] : [item, otherItem] })
      })
      mockFetchChatList.mockImplementation(async (conversationId) => ({
        data: [
          {
            id: `msg-${conversationId}`,
            query: 'Q',
            answer: 'A',
            message_files: [],
            feedback: null,
            retriever_resources: [],
            agent_thoughts: null,
            parent_message_id: null,
            inputs: {
              topic: conversationId === 'conversation-1' ? 'saved-topic' : 'other-topic',
            },
            status: 'normal',
            extra_contents: [],
          },
        ],
      }))
      mockRenameConversation
        .mockReturnValueOnce(pendingRename.promise)
        .mockResolvedValueOnce(undefined)
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)

      const { result } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.currentConversationId).toBe('conversation-1')
        expect(result.current.currentConversationInputs).toEqual({ topic: 'saved-topic' })
      })

      act(() => {
        result.current.setCurrentConversationInputs({ topic: 'edited-before-rename' })
      })
      expect(result.current.currentConversationInputs).toEqual({ topic: 'edited-before-rename' })

      // Optimistic rename must preserve local edits.
      act(() => {
        void result.current.handleRenameConversation('conversation-1', 'Optimistic Name', {
          onSuccess: vi.fn(),
        })
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Optimistic Name')
      })
      expect(result.current.currentConversationInputs).toEqual({ topic: 'edited-before-rename' })

      // Edits made while rename is pending must survive rollback on rename failure.
      act(() => {
        result.current.setCurrentConversationInputs({ topic: 'edited-while-pending' })
      })
      await act(async () => {
        pendingRename.reject(new Error('Rename failed'))
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Original Name')
      })
      expect(result.current.currentConversationInputs).toEqual({ topic: 'edited-while-pending' })

      // Successful rename and pin (including server list reload) must preserve local edits.
      await act(async () => {
        serverName = 'Persisted Name'
        await result.current.handleRenameConversation('conversation-1', 'Persisted Name', {
          onSuccess: vi.fn(),
        })
      })
      expect(result.current.currentConversationInputs).toEqual({ topic: 'edited-while-pending' })

      act(() => {
        void result.current.handlePinConversation('conversation-1')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList.map(({ id }) => id)).toEqual([
          'conversation-1',
        ])
      })
      expect(result.current.currentConversationInputs).toEqual({ topic: 'edited-while-pending' })

      await act(async () => {
        serverPinned = true
        pendingPin.resolve()
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList[0]).toMatchObject({
          id: 'conversation-1',
          name: 'Persisted Name',
        })
      })
      expect(result.current.currentConversationInputs).toEqual({ topic: 'edited-while-pending' })

      // Switching to a different conversation still resyncs inputs from its latest message.
      act(() => {
        result.current.handleChangeConversation('conversation-2')
      })
      await waitFor(() => {
        expect(result.current.currentConversationInputs).toEqual({ topic: 'other-topic' })
      })
    })

    it('updates a pending pinned conversation in place when its generated name arrives and preserves that title if pin fails', async () => {
      const pendingName = createDeferred<ConversationItem>()
      const pendingPin = createDeferred<void>()
      const existingConv = createConversationItem({ id: 'conversation-1', name: 'Existing' })
      const newConvInitial = createConversationItem({
        id: 'conversation-new',
        name: 'New conversation',
      })
      const newConvGenerated = createConversationItem({
        id: 'conversation-new',
        name: 'Generated Title',
        inputs: { topic: 'optimistic' },
        introduction: 'Generated intro',
      })

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({ data: pinned ? [] : [existingConv] }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockReturnValueOnce(pendingName.promise)
      mockPinConversation.mockReturnValueOnce(pendingPin.promise)

      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([existingConv])
      })

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({ data: pinned ? [] : [newConvInitial, existingConv] }),
      )
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([newConvInitial, existingConv])
      })
      await waitFor(() =>
        expect(queryClient.isFetching({ queryKey: shareQueryKeys.conversations })).toBe(0),
      )

      // Pin the newly created conversation while automatic name generation is still pending.
      act(() => {
        void result.current.handlePinConversation('conversation-new')
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([newConvInitial])
        expect(result.current.conversationList).toEqual([existingConv])
      })

      mockFetchConversations.mockClear()

      // Generated name arrives before pin settles: update the pinned entry in place without duplicating it.
      await act(async () => {
        pendingName.resolve(newConvGenerated)
      })
      await waitFor(() => {
        expect(result.current.pinnedConversationList).toEqual([newConvGenerated])
      })
      expect(result.current.conversationList).toEqual([existingConv])
      expect(mockFetchConversations).not.toHaveBeenCalled()

      // Pin fails afterwards: rollback moves the conversation back to unpinned with the generated title intact.
      await act(async () => {
        pendingPin.reject(new Error('Pin failed'))
      })
      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
      expect(result.current.pinnedConversationList).toEqual([])
      expect(result.current.conversationList).toEqual([newConvGenerated, existingConv])
      expect(mockFetchConversations).not.toHaveBeenCalled()
    })

    it('rebases an in-flight manual rename rollback baseline when a generated title arrives and restores it on failure', async () => {
      const pendingName = createDeferred<ConversationItem>()
      const pendingRename = createDeferred<void>()
      const existingConv = createConversationItem({ id: 'conversation-1', name: 'Existing' })
      const newConvPlaceholder = createConversationItem({
        id: 'conversation-new',
        name: 'New conversation',
      })
      const newConvGenerated = createConversationItem({
        id: 'conversation-new',
        name: 'Generated Title',
        inputs: { topic: 'generated' },
        introduction: 'Generated intro',
      })

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({ data: pinned ? [] : [existingConv] }),
      )
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockGenerationConversationName.mockReturnValueOnce(pendingName.promise)
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)

      const { result, queryClient } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([existingConv])
      })

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) =>
        createConversationData({ data: pinned ? [] : [newConvPlaceholder, existingConv] }),
      )
      act(() => {
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([newConvPlaceholder, existingConv])
      })
      await waitFor(() =>
        expect(queryClient.isFetching({ queryKey: shareQueryKeys.conversations })).toBe(0),
      )

      const onSuccess = vi.fn()
      act(() => {
        void result.current.handleRenameConversation('conversation-new', 'Manual Title', {
          onSuccess,
        })
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Manual Title')
        expect(result.current.currentConversationItem?.name).toBe('Manual Title')
      })

      mockFetchConversations.mockClear()

      // Generated title arrives while manual rename is pending: keep optimistic title in-flight.
      await act(async () => {
        pendingName.resolve(newConvGenerated)
      })
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([
          { ...newConvGenerated, name: 'Manual Title' },
          existingConv,
        ])
      })
      expect(result.current.currentConversationItem).toEqual({
        ...newConvGenerated,
        name: 'Manual Title',
      })
      expect(mockFetchConversations).not.toHaveBeenCalled()

      // Manual rename fails: rollback must restore the generated title instead of the placeholder.
      await act(async () => {
        pendingRename.reject(new Error('Rename failed'))
      })
      expect(await screen.findByText('requestErrors.generic.unknown')).toBeInTheDocument()
      expect(onSuccess).not.toHaveBeenCalled()
      expect(result.current.conversationRenaming).toBe(false)
      expect(result.current.conversationList).toEqual([newConvGenerated, existingConv])
      expect(result.current.currentConversationItem).toEqual(newConvGenerated)
      expect(mockFetchConversations).not.toHaveBeenCalled()
    })

    async function setupInterruptedRefreshDuringRename() {
      const pendingRename = createDeferred<void>()
      const interruptedRefresh = createDeferred<AppConversationData>()
      const pendingGeneratedName = createDeferred<ConversationItem>()
      const existingConv = createConversationItem({
        id: 'conversation-1',
        name: 'Original Name',
      })
      const newConv = createConversationItem({
        id: 'conversation-new',
        name: 'New Conversation',
      })
      let serverName = 'Original Name'
      let serverHasNewConv = false
      let unpinnedCallCount = 0

      mockFetchConversations.mockImplementation(async (_source, _appId, _lastId, pinned) => {
        if (pinned) return createConversationData({ data: [] })
        unpinnedCallCount += 1
        if (unpinnedCallCount === 2) return interruptedRefresh.promise
        return createConversationData({
          data: serverHasNewConv
            ? [newConv, { ...existingConv, name: serverName }]
            : [{ ...existingConv, name: serverName }],
        })
      })
      mockFetchChatList.mockResolvedValue({ data: [] })
      mockRenameConversation.mockReturnValueOnce(pendingRename.promise)
      mockGenerationConversationName.mockReturnValueOnce(pendingGeneratedName.promise)

      const { result, unmount } = await renderWithClient(() => useChatWithHistory())
      await waitFor(() => {
        expect(result.current.conversationList).toEqual([existingConv])
      })
      expect(unpinnedCallCount).toBe(1)

      const onSuccess = vi.fn()
      act(() => {
        void result.current.handleRenameConversation('conversation-1', 'Updated Name', {
          onSuccess,
        })
      })
      await waitFor(() => {
        expect(result.current.conversationList[0]!.name).toBe('Updated Name')
      })

      // Completing a new conversation while rename is pending starts a list refresh.
      act(() => {
        serverHasNewConv = true
        result.current.handleNewConversationCompleted('conversation-new')
      })
      await waitFor(() => {
        expect(unpinnedCallCount).toBe(2)
      })

      return {
        result,
        unmount,
        onSuccess,
        pendingRename,
        interruptedRefresh,
        pendingGeneratedName,
        existingConv,
        newConv,
        getUnpinnedCallCount: () => unpinnedCallCount,
        setServerName: (name: string) => {
          serverName = name
        },
      }
    }

    it('restarts a list refresh started after rename onMutate when rename settles (success)', async () => {
      const {
        result,
        unmount,
        onSuccess,
        pendingRename,
        interruptedRefresh,
        pendingGeneratedName,
        existingConv,
        newConv,
        getUnpinnedCallCount,
        setServerName,
      } = await setupInterruptedRefreshDuringRename()

      // Settling rename cancels that in-flight refresh and restarts it once mutations finish.
      await act(async () => {
        setServerName('Updated Name')
        pendingRename.resolve()
      })

      // A stale response on the cancelled request must not overwrite the restarted refresh.
      await act(async () => {
        interruptedRefresh.resolve(createConversationData({ data: [existingConv] }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      await waitFor(() => {
        expect(getUnpinnedCallCount()).toBe(3)
        expect(result.current.conversationList).toEqual([
          newConv,
          { ...existingConv, name: 'Updated Name' },
        ])
      })
      expect(result.current.conversationRenaming).toBe(false)
      expect(onSuccess).toHaveBeenCalledOnce()

      unmount()
      pendingGeneratedName.resolve(newConv)
    })

    it('restarts a list refresh started after rename onMutate when rename settles (error)', async () => {
      const {
        result,
        unmount,
        onSuccess,
        pendingRename,
        interruptedRefresh,
        pendingGeneratedName,
        existingConv,
        newConv,
        getUnpinnedCallCount,
      } = await setupInterruptedRefreshDuringRename()

      // Settling rename cancels that in-flight refresh and restarts it once mutations finish.
      await act(async () => {
        pendingRename.reject(new Error('Rename failed'))
      })

      // A stale response on the cancelled request must not overwrite the restarted refresh.
      await act(async () => {
        interruptedRefresh.resolve(createConversationData({ data: [existingConv] }))
        await new Promise((resolve) => setTimeout(resolve, 0))
      })

      await waitFor(() => {
        expect(getUnpinnedCallCount()).toBe(3)
        expect(result.current.conversationList).toEqual([
          newConv,
          { ...existingConv, name: 'Original Name' },
        ])
      })
      expect(result.current.conversationRenaming).toBe(false)
      expect(onSuccess).not.toHaveBeenCalled()

      unmount()
      pendingGeneratedName.resolve(newConv)
    })

    it.each(['unmount-remount', 'rerender'] as const)(
      'scopes deferred pin refresh to installed app A so settling A does not refetch installed app B while B rename is pending (%s)',
      async (navigationMode) => {
        const pendingPinA = createDeferred<void>()
        const pendingRenameB = createDeferred<void>()
        const installedAppA = createInstalledAppInfo('installed-app-a', 'Installed App A')
        const installedAppB = createInstalledAppInfo('installed-app-b', 'Installed App B')
        const convA = createConversationItem({ id: 'conv-a', name: 'App A Conv' })
        const convB = createConversationItem({ id: 'conv-b', name: 'App B Conv' })
        let appAPinned = false
        let appBName = 'App B Conv'

        localStorage.setItem(
          CONVERSATION_ID_INFO,
          JSON.stringify({
            'installed-app-a': { 'user-1': 'conv-a', DEFAULT: 'conv-a' },
            'installed-app-b': { 'user-1': 'conv-b', DEFAULT: 'conv-b' },
          }),
        )

        mockFetchConversations.mockImplementation(async (_source, targetAppId, _lastId, pinned) => {
          if (targetAppId === 'installed-app-a') {
            if (pinned) return createConversationData({ data: appAPinned ? [convA] : [] })
            return createConversationData({ data: appAPinned ? [] : [convA] })
          }
          if (pinned) return createConversationData({ data: [] })
          return createConversationData({ data: [{ ...convB, name: appBName }] })
        })
        mockFetchChatList.mockResolvedValue({ data: [] })
        mockPinConversation.mockReturnValueOnce(pendingPinA.promise)
        mockRenameConversation.mockReturnValueOnce(pendingRenameB.promise)

        useWebAppStore.setState(initialAppState)
        const queryClient = createQueryClient()

        const appAView = renderHook(
          ({ app }: { app: InstalledAppResponse }) => useChatWithHistory(app),
          {
            initialProps: { app: installedAppA },
            wrapper: createWrapper(queryClient),
          },
        )
        await waitFor(() => expect(queryClient.isFetching()).toBe(0))
        await waitFor(() => {
          expect(appAView.result.current.conversationList).toEqual([convA])
        })

        act(() => {
          void appAView.result.current.handlePinConversation('conv-a')
        })
        await waitFor(() => {
          expect(appAView.result.current.pinnedConversationList).toEqual([convA])
        })

        let activeResult = appAView.result
        if (navigationMode === 'unmount-remount') {
          appAView.unmount()
          const appBView = renderHook(() => useChatWithHistory(installedAppB), {
            wrapper: createWrapper(queryClient),
          })
          activeResult = appBView.result
        } else {
          appAView.rerender({ app: installedAppB })
        }

        await waitFor(() => expect(queryClient.isFetching()).toBe(0))
        await waitFor(() => {
          expect(activeResult.current.conversationList).toEqual([convB])
        })

        const onRenameBSuccess = vi.fn()
        act(() => {
          void activeResult.current.handleRenameConversation('conv-b', 'App B Optimistic', {
            onSuccess: onRenameBSuccess,
          })
        })
        await waitFor(() => {
          expect(activeResult.current.conversationList[0]!.name).toBe('App B Optimistic')
          expect(activeResult.current.currentConversationItem?.name).toBe('App B Optimistic')
        })

        // Settling App A's pin while App B's rename is still pending must invalidate only App A's
        // conversation queries and never refetch App B's lists or revert App B's optimistic title.
        mockFetchConversations.mockClear()
        await act(async () => {
          appAPinned = true
          pendingPinA.resolve()
        })

        const appAPinnedKey = shareQueryKeys.conversationList(null, {
          appSourceType: AppSourceType.installedApp,
          appId: 'installed-app-a',
          pinned: true,
          limit: 100,
        })
        const appAUnpinnedKey = shareQueryKeys.conversationList(null, {
          appSourceType: AppSourceType.installedApp,
          appId: 'installed-app-a',
          pinned: false,
          limit: 100,
        })
        const appBPinnedKey = shareQueryKeys.conversationList(null, {
          appSourceType: AppSourceType.installedApp,
          appId: 'installed-app-b',
          pinned: true,
          limit: 100,
        })
        const appBUnpinnedKey = shareQueryKeys.conversationList(null, {
          appSourceType: AppSourceType.installedApp,
          appId: 'installed-app-b',
          pinned: false,
          limit: 100,
        })
        await waitFor(() => {
          expect(queryClient.getQueryState(appAPinnedKey)?.isInvalidated).toBe(true)
          expect(queryClient.getQueryState(appAUnpinnedKey)?.isInvalidated).toBe(true)
        })
        expect(queryClient.getQueryState(appBPinnedKey)?.isInvalidated).toBe(false)
        expect(queryClient.getQueryState(appBUnpinnedKey)?.isInvalidated).toBe(false)
        expect(mockFetchConversations).not.toHaveBeenCalled()
        expect(activeResult.current.conversationList[0]!.name).toBe('App B Optimistic')
        expect(activeResult.current.currentConversationItem?.name).toBe('App B Optimistic')

        await act(async () => {
          appBName = 'App B Optimistic'
          pendingRenameB.resolve()
        })
        await waitFor(() => expect(onRenameBSuccess).toHaveBeenCalledOnce())
        expect(activeResult.current.conversationList[0]!.name).toBe('App B Optimistic')
        expect(activeResult.current.currentConversationItem?.name).toBe('App B Optimistic')
      },
    )
  })
})
