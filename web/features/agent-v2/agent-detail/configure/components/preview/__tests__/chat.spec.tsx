import type { ComponentProps, ReactNode } from 'react'
import type { AgentPreviewChatController } from '../chat-conversation'
import type { AgentChatRuntimeEmptyStateProps } from '../chat-runtime'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { SpeechToTextTarget } from '@/app/components/base/voice-input/types'
import type { AgentSoulConfigFormState } from '@/features/agent-v2/agent-composer/form-state'
import { toast } from '@langgenius/dify-ui/toast'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createStore, Provider as JotaiProvider } from 'jotai'
import { createRef, useState } from 'react'
import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import { agentComposerDraftAtom } from '@/features/agent-v2/agent-composer/store'
import { agentComposerModelAtom } from '@/features/agent-v2/agent-composer/store-modules/model'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import { consoleQuery } from '@/service/console'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { render } from '@/test/console/render'
import { seedRegisteredConsoleStateFixture } from '@/test/console/state-fixture'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { TransferMethod } from '@/types/app'
import { sendBuildChatMessage } from '../build-chat-request'
import { AgentChatRuntime } from '../chat-runtime'
import { sendPreviewChatMessage } from '../preview-chat-request'

const useChatMock = vi.hoisted(() => vi.fn())
const handleSendMock = vi.hoisted(() => vi.fn())
const stopCallbackRef = vi.hoisted(() => ({
  current: undefined as undefined | ((taskId: string) => void),
}))
const sendResultRef = vi.hoisted(() => ({
  current: undefined as unknown,
}))
const chatMessagesGetMock = vi.hoisted(() => vi.fn())
const suggestedQuestionsGetMock = vi.hoisted(() => vi.fn())
const stopPostMock = vi.hoisted(() => vi.fn())
const mockConsoleState = vi.hoisted(() => ({
  deploymentEdition: 'COMMUNITY' as 'CLOUD' | 'COMMUNITY' | 'ENTERPRISE',
}))

vi.mock('@langgenius/dify-ui/toast', () => ({
  toast: {
    error: vi.fn(),
  },
}))

const mockToastError = vi.mocked(toast.error)

vi.mock('@/features/system-features/state', async () => {
  const { createSystemFeaturesStateModuleMock } = await import('@/test/console/state-fixture')
  return createSystemFeaturesStateModuleMock(() => mockConsoleState)
})

vi.mock('@/next/dynamic', async () => {
  const { useState } = await import('react')

  return {
    default: () =>
      function MockChat(props: {
        answerActionPosition?: 'auto' | 'below'
        onSend: (message: string, files?: FileEntity[]) => unknown
        onStopResponding: () => void
        sendButtonLabel?: string
        sendButtonLoading?: boolean
        showPromptLog?: boolean
        footerNotice?: string
        chatNode?: ReactNode
        chatList?: Array<{
          id: string
          content: string
          children?: Array<{ id: string; content: string }>
        }>
        noChatInput?: boolean
        showRegenerate?: boolean
        speechToTextTarget?: SpeechToTextTarget
        onBeforeSpeechToText?: () => Promise<unknown>
      }) {
        const [sent, setSent] = useState(false)
        const [initialChatList] = useState(props.chatList ?? [])
        const initialVisibleMessages = initialChatList.flatMap((item) => [
          item,
          ...(item.children ?? []),
        ])

        return (
          <div
            role="region"
            aria-label="chat"
            data-send-button-label={props.sendButtonLabel ?? ''}
            data-send-button-loading={String(!!props.sendButtonLoading)}
            data-answer-action-position={props.answerActionPosition ?? 'auto'}
            data-show-prompt-log={String(!!props.showPromptLog)}
            data-footer-notice={props.footerNotice ?? ''}
            data-no-chat-input={String(!!props.noChatInput)}
            data-show-regenerate={String(!!props.showRegenerate)}
            data-speech-agent-id={
              props.speechToTextTarget?.type === 'agent' ? props.speechToTextTarget.agentId : ''
            }
            data-speech-draft-type={
              props.speechToTextTarget?.type === 'agent' ? props.speechToTextTarget.draftType : ''
            }
          >
            {props.chatNode}
            {initialVisibleMessages.map((item) => (
              <span key={item.id}>{item.content}</span>
            ))}
            <span>{`sessionSent:${sent ? 'yes' : 'no'}`}</span>
            <button
              type="button"
              onClick={() => {
                setSent(true)
                sendResultRef.current = props.onSend('hello')
              }}
            >
              send
            </button>
            <button
              type="button"
              onClick={() => {
                setSent(true)
                sendResultRef.current = props.onSend('read this file', [
                  {
                    id: 'file-1',
                    name: 'brief.docx',
                    size: 1024,
                    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    progress: 100,
                    transferMethod: TransferMethod.local_file,
                    supportFileType: 'document',
                    uploadedId: 'uploaded-file-1',
                  },
                ])
              }}
            >
              send with document
            </button>
            <button type="button" onClick={props.onStopResponding}>
              stop
            </button>
            <button type="button" onClick={() => void props.onBeforeSpeechToText?.()}>
              before speech
            </button>
          </div>
        )
      },
  }
})

vi.mock('@/app/components/base/chat/chat/chat-input-area', () => ({
  default: function MockChatInputArea({
    footerNotice,
    footerNoticeTooltip,
    speechToTextTarget,
  }: {
    footerNotice?: ReactNode
    footerNoticeTooltip?: ReactNode
    speechToTextTarget?: SpeechToTextTarget
  }) {
    const [inputValue, setInputValue] = useState('')

    return (
      <div
        role="group"
        aria-label="voice input"
        data-speech-agent-id={
          speechToTextTarget?.type === 'agent' ? speechToTextTarget.agentId : ''
        }
        data-speech-draft-type={
          speechToTextTarget?.type === 'agent' ? speechToTextTarget.draftType : ''
        }
      >
        <textarea
          aria-label="chat draft"
          value={inputValue}
          onChange={(event) => setInputValue(event.target.value)}
        />
        {footerNotice}
        {footerNoticeTooltip !== undefined && footerNoticeTooltip !== null && (
          <button type="button" aria-label="sandbox notice info">
            {footerNoticeTooltip}
          </button>
        )}
      </div>
    )
  },
}))

vi.mock('@/app/components/base/chat/chat/hooks', () => ({
  useChat: useChatMock.mockImplementation(
    (
      _config: unknown,
      _formSettings: unknown,
      chatList: unknown[],
      stopCallback: (taskId: string) => void,
    ) => {
      stopCallbackRef.current = stopCallback

      return {
        chatList,
        setTargetMessageId: vi.fn(),
        isResponding: false,
        handleSend: handleSendMock,
        suggestedQuestions: [],
        handleStop: () => stopCallback('task-1'),
        handleAnnotationAdded: vi.fn(),
        handleAnnotationEdited: vi.fn(),
        handleAnnotationRemoved: vi.fn(),
      }
    },
  ),
}))

vi.mock('@/app/components/header/account-setting/model-provider-page/hooks', () => ({
  useTextGenerationCurrentProviderAndModelAndModelList: () => ({
    textGenerationModelList: [
      {
        provider: 'openai',
        models: [
          {
            model: 'gpt-4',
            features: [],
          },
        ],
      },
    ],
  }),
}))

vi.mock('@/service/console', async () => {
  const { skipToken } = await import('@tanstack/react-query')
  const getChatMessagesQueryKey = (input: unknown) => ['agent-chat-conversation-messages', input]

  return {
    consoleClient: {
      agent: {
        byAgentId: {
          chatMessages: {
            get: chatMessagesGetMock,
            byMessageId: {
              suggestedQuestions: {
                get: suggestedQuestionsGetMock,
              },
            },
            byTaskId: {
              stop: {
                post: stopPostMock,
              },
            },
          },
        },
      },
    },
    consoleQuery: {
      account: {
        profile: {
          get: {
            queryKey: () => [['console', 'account', 'profile', 'get'], { type: 'query' }],
          },
        },
      },
      agent: {
        byAgentId: {
          chatMessages: {
            get: {
              queryKey: ({ input }: { input: unknown }) => getChatMessagesQueryKey(input),
              queryOptions: ({ input }: { input: unknown }) => ({
                queryKey: getChatMessagesQueryKey(input),
                queryFn: input === skipToken ? skipToken : () => chatMessagesGetMock(input),
              }),
            },
          },
        },
      },
    },
  }
})

function renderUnconfiguredEmptyState({ showUnconfiguredNotice }: AgentChatRuntimeEmptyStateProps) {
  return showUnconfiguredNotice ? (
    <span>agentV2.agentDetail.configure.preview.unconfiguredNotice</span>
  ) : null
}

function renderPreviewChat(
  props?: Partial<ComponentProps<typeof AgentChatRuntime>>,
  draftOverrides?: Partial<AgentSoulConfigFormState>,
) {
  const store = createStore()
  seedRegisteredConsoleStateFixture(store)
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })
  seedAccountProfileQuery(queryClient, { avatar_url: '', name: 'User' })
  store.set(agentComposerModelAtom, {
    provider: 'openai',
    model: 'gpt-4',
  })
  store.set(agentComposerPromptAtom, 'You are helpful.')
  if (draftOverrides) {
    store.set(agentComposerDraftAtom, {
      ...store.get(agentComposerDraftAtom),
      ...draftOverrides,
    })
  }

  return {
    queryClient,
    ...render(
      <QueryClientProvider client={queryClient}>
        <JotaiProvider store={store}>
          <AgentChatRuntime
            agentId="agent-1"
            clearChatList={false}
            inputPlaceholder="Message agent"
            renderEmptyState={() => null}
            sendMessage={sendPreviewChatMessage}
            onClearChatListChange={vi.fn()}
            {...props}
          />
        </JotaiProvider>
      </QueryClientProvider>,
    ),
  }
}

function RuntimeConversationHarness() {
  const [conversationId, setConversationId] = useState<string | null>(null)

  return (
    <AgentChatRuntime
      agentId="agent-1"
      clearChatList={false}
      conversationId={conversationId}
      inputPlaceholder="Message agent"
      renderEmptyState={() => null}
      sendMessage={sendPreviewChatMessage}
      onClearChatListChange={vi.fn()}
      onConversationIdChange={setConversationId}
    />
  )
}

function RuntimeClearCommandHarness({ inputPlaceholder }: { inputPlaceholder: string }) {
  const [clearChatList, setClearChatList] = useState(true)

  return (
    <AgentChatRuntime
      agentId="agent-1"
      clearChatList={clearChatList}
      inputPlaceholder={inputPlaceholder}
      renderEmptyState={() => null}
      sendMessage={sendPreviewChatMessage}
      onClearChatListChange={setClearChatList}
    />
  )
}

function renderPreviewChatWithConversationHarness() {
  const store = createStore()
  seedRegisteredConsoleStateFixture(store)
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })
  seedAccountProfileQuery(queryClient, { avatar_url: '', name: 'User' })
  store.set(agentComposerModelAtom, {
    provider: 'openai',
    model: 'gpt-4',
  })
  store.set(agentComposerPromptAtom, 'You are helpful.')

  return render(
    <QueryClientProvider client={queryClient}>
      <JotaiProvider store={store}>
        <RuntimeConversationHarness />
      </JotaiProvider>
    </QueryClientProvider>,
  )
}

function renderPreviewChatWithClearCommandHarness() {
  const store = createStore()
  seedRegisteredConsoleStateFixture(store)
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  })
  seedAccountProfileQuery(queryClient, { avatar_url: '', name: 'User' })
  store.set(agentComposerModelAtom, {
    provider: 'openai',
    model: 'gpt-4',
  })
  store.set(agentComposerPromptAtom, 'You are helpful.')

  const renderHarness = (inputPlaceholder: string) => (
    <QueryClientProvider client={queryClient}>
      <JotaiProvider store={store}>
        <RuntimeClearCommandHarness inputPlaceholder={inputPlaceholder} />
      </JotaiProvider>
    </QueryClientProvider>
  )

  return {
    ...render(renderHarness('Message agent')),
    renderHarness,
  }
}

describe('AgentPreviewChat', () => {
  beforeEach(() => {
    mockConsoleState.deploymentEdition = 'COMMUNITY'
    useChatMock.mockClear()
    handleSendMock.mockClear()
    chatMessagesGetMock.mockResolvedValue({ data: [] })
    suggestedQuestionsGetMock.mockResolvedValue({ data: [] })
    stopPostMock.mockClear()
    stopPostMock.mockResolvedValue({ result: 'success' })
    mockToastError.mockClear()
    stopCallbackRef.current = undefined
    sendResultRef.current = undefined
  })

  it('should keep build and preview chat requests independently replaceable', () => {
    const buildHandleSend = vi.fn()
    const previewHandleSend = vi.fn()
    const callbacks = {
      onSendSettled: vi.fn(),
    }
    const buildData = {
      query: 'Build an agent',
      draft_type: 'debug_build',
    }
    const previewData = {
      query: 'Preview the agent',
    }

    expect(sendBuildChatMessage).not.toBe(sendPreviewChatMessage)

    sendBuildChatMessage({
      agentId: 'agent-1',
      callbacks,
      data: buildData,
      handleSend: buildHandleSend,
    })
    sendPreviewChatMessage({
      agentId: 'agent-1',
      callbacks,
      data: previewData,
      handleSend: previewHandleSend,
    })

    expect(buildHandleSend).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      buildData,
      callbacks,
    )
    expect(previewHandleSend).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      previewData,
      callbacks,
    )
  })

  it('should bind Agent preview voice input to the normal Agent draft', () => {
    renderPreviewChat({
      renderEmptyState: () => null,
    })

    expect(screen.getByRole('group', { name: 'voice input' })).toHaveAttribute(
      'data-speech-agent-id',
      'agent-1',
    )
    expect(screen.getByRole('group', { name: 'voice input' })).toHaveAttribute(
      'data-speech-draft-type',
      'draft',
    )
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-speech-agent-id',
      'agent-1',
    )
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-speech-draft-type',
      'draft',
    )
  })

  it('should bind Agent build voice input to the account build draft', () => {
    renderPreviewChat({
      draftType: 'debug_build',
      renderEmptyState: () => null,
    })

    expect(screen.getByRole('group', { name: 'voice input' })).toHaveAttribute(
      'data-speech-draft-type',
      'debug_build',
    )
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-speech-draft-type',
      'debug_build',
    )
  })

  it('should bind pre-checkout Build voice input to the normal Agent draft', () => {
    renderPreviewChat({
      draftType: 'debug_build',
      speechToTextDraftType: 'draft',
      renderEmptyState: () => null,
    })

    expect(screen.getByRole('group', { name: 'voice input' })).toHaveAttribute(
      'data-speech-draft-type',
      'draft',
    )
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-speech-draft-type',
      'draft',
    )
  })

  it('should keep answer regeneration available when the chat input is external', () => {
    renderPreviewChat()

    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-answer-action-position',
      'auto',
    )
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-no-chat-input',
      'true',
    )
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-show-regenerate',
      'true',
    )
  })

  it('should expose the owning save-before-transcribe callback', () => {
    const onBeforeSpeechToText = vi.fn().mockResolvedValue(undefined)
    renderPreviewChat({ onBeforeSpeechToText })

    fireEvent.click(screen.getByRole('button', { name: 'before speech' }))

    expect(onBeforeSpeechToText).toHaveBeenCalledTimes(1)
  })

  it('should initialize preview chat with the stable debug conversation history', async () => {
    chatMessagesGetMock.mockResolvedValue({
      data: [
        {
          id: 'message-1',
          conversation_id: 'debug-conversation-1',
          query: 'previous question',
          answer: 'previous answer',
          inputs: {},
          message: [],
          message_files: [],
          agent_thoughts: [],
          feedbacks: [],
          answer_tokens: 3,
          message_tokens: 2,
          provider_response_latency: 1,
          status: 'success',
          from_source: 'console',
        },
      ],
    })

    renderPreviewChat({
      conversationId: 'debug-conversation-1',
    })

    await waitFor(() => expect(useChatMock).toHaveBeenCalled())

    expect(chatMessagesGetMock).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
      },
      query: {
        conversation_id: 'debug-conversation-1',
      },
    })
    expect(useChatMock).toHaveBeenLastCalledWith(
      expect.any(Object),
      expect.any(Object),
      expect.arrayContaining([
        expect.objectContaining({
          id: 'question-message-1',
          content: 'previous question',
          children: expect.arrayContaining([
            expect.objectContaining({
              id: 'message-1',
              content: 'previous answer',
            }),
          ]),
        }),
      ]),
      expect.any(Function),
      false,
      expect.any(Function),
      'debug-conversation-1',
      { isNewAgent: true },
    )
  })

  it('should preserve the input draft when cached conversation history refreshes', async () => {
    const user = userEvent.setup()
    const conversationInput = {
      params: {
        agent_id: 'agent-1',
      },
      query: {
        conversation_id: 'debug-conversation-1',
      },
    }
    const { queryClient } = renderPreviewChat({
      conversationId: 'debug-conversation-1',
      renderEmptyState: () => null,
    })
    const input = await screen.findByRole('textbox', { name: 'chat draft' })
    const conversationQueryKey = consoleQuery.agent.byAgentId.chatMessages.get.queryKey({
      input: conversationInput,
    })

    await user.type(input, 'Keep this draft')
    const updatedAt = queryClient.getQueryState(conversationQueryKey)?.dataUpdatedAt ?? 0
    act(() => {
      queryClient.setQueryData(
        conversationQueryKey,
        {
          data: [
            {
              id: 'message-1',
              conversation_id: 'debug-conversation-1',
              query: 'previous question',
              answer: 'refreshed answer',
              inputs: {},
              message: [],
              message_files: [],
              agent_thoughts: [],
              feedbacks: [],
              answer_tokens: 3,
              message_tokens: 2,
              metadata: {},
              provider_response_latency: 1,
              status: 'success',
              from_source: 'console',
            },
          ],
          has_more: false,
          limit: 20,
        },
        {
          updatedAt: updatedAt + 1,
        },
      )
    })

    expect(queryClient.getQueryState(conversationQueryKey)?.dataUpdatedAt).toBe(updatedAt + 1)
    expect(await screen.findByText('refreshed answer')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'chat draft' })).toHaveValue('Keep this draft')
  })

  it('should preserve the footer input draft when cached conversation history refreshes', async () => {
    chatMessagesGetMock.mockResolvedValue({
      data: [
        {
          id: 'message-1',
          conversation_id: 'debug-conversation-1',
          query: 'previous question',
          answer: 'previous answer',
          inputs: {},
          message: [],
          message_files: [],
          agent_thoughts: [],
          feedbacks: [],
          answer_tokens: 3,
          message_tokens: 2,
          provider_response_latency: 1,
          status: 'success',
          from_source: 'console',
        },
      ],
    })
    const user = userEvent.setup()
    const conversationInput = {
      params: {
        agent_id: 'agent-1',
      },
      query: {
        conversation_id: 'debug-conversation-1',
      },
    }
    const { queryClient } = renderPreviewChat({
      conversationId: 'debug-conversation-1',
    })
    const input = await screen.findByRole('textbox', { name: 'chat draft' })
    const conversationQueryKey = consoleQuery.agent.byAgentId.chatMessages.get.queryKey({
      input: conversationInput,
    })

    await user.type(input, 'Keep this footer draft')
    const updatedAt = queryClient.getQueryState(conversationQueryKey)?.dataUpdatedAt ?? 0
    act(() => {
      queryClient.setQueryData(
        conversationQueryKey,
        (currentData) => {
          if (!currentData) return currentData

          return {
            ...currentData,
            data: currentData.data.map((message) => ({
              ...message,
              answer: 'refreshed answer',
            })),
          }
        },
        {
          updatedAt: updatedAt + 1,
        },
      )
    })

    expect(queryClient.getQueryState(conversationQueryKey)?.dataUpdatedAt).toBe(updatedAt + 1)
    expect(await screen.findByText('refreshed answer')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-no-chat-input',
      'true',
    )
    expect(screen.getByRole('textbox', { name: 'chat draft' })).toHaveValue(
      'Keep this footer draft',
    )
  })

  it('should deliver non-image attachments even when the selected model does not support vision', async () => {
    renderPreviewChat()

    fireEvent.click(screen.getByRole('button', { name: 'send with document' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    expect(handleSendMock).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      expect.objectContaining({
        files: [expect.objectContaining({ id: 'file-1', name: 'brief.docx' })],
      }),
      expect.any(Object),
    )
  })

  it('should save draft before sending preview chat through the agent chat endpoints', async () => {
    const saveDraftBeforeRun = vi.fn().mockResolvedValue(undefined)
    renderPreviewChat({
      onSaveDraftBeforeRun: saveDraftBeforeRun,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    expect(saveDraftBeforeRun).toHaveBeenCalledTimes(1)
    expect(saveDraftBeforeRun.mock.invocationCallOrder[0]).toBeLessThan(
      handleSendMock.mock.invocationCallOrder[0]!,
    )
    expect(handleSendMock).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      expect.not.objectContaining({
        draft_type: expect.anything(),
        model_config: expect.anything(),
      }),
      expect.objectContaining({
        onGetConversationMessages: expect.any(Function),
        onGetSuggestedQuestions: expect.any(Function),
      }),
    )

    const firstCall = handleSendMock.mock.calls.at(0)
    expect(firstCall).toBeDefined()

    const callbacks = firstCall![2]
    await callbacks.onGetConversationMessages('conversation-1')
    await callbacks.onGetSuggestedQuestions('message-1')

    expect(chatMessagesGetMock).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
      },
      query: {
        conversation_id: 'conversation-1',
      },
    })
    expect(suggestedQuestionsGetMock).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
        message_id: 'message-1',
      },
    })

    fireEvent.click(screen.getByRole('button', { name: 'stop' }))

    expect(stopPostMock).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
        task_id: 'task-1',
      },
    })
  })

  it('should map agent SSE error events to chat send errors', async () => {
    renderPreviewChat()

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    expect(
      callbacks.onUnhandledEvent({
        event: 'error',
        conversation_id: 'conversation-1',
        message_id: 'message-1',
        code: 'agent_run_failed',
        message: 'Agent execution failed',
      }),
    ).toEqual({
      conversationId: 'conversation-1',
      messageId: 'message-1',
      errorCode: 'agent_run_failed',
      errorMessage: 'Agent execution failed',
    })
    expect(
      callbacks.onUnhandledEvent({
        event: 'unknown',
        message: 'Ignored',
      }),
    ).toBeUndefined()
    expect(mockToastError).not.toHaveBeenCalled()
  })

  it('should show a dedicated error toast when an agent run reaches the time limit', async () => {
    renderPreviewChat()

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    expect(
      callbacks.onUnhandledEvent({
        event: 'error',
        code: 'agent_run_limit_exceeded',
        status: 400,
        message: 'Agent run exceeded the configured limit of 3600 seconds',
      }),
    ).toEqual({
      conversationId: undefined,
      messageId: undefined,
      errorCode: 'agent_run_limit_exceeded',
      errorMessage: 'Agent run exceeded the configured limit of 3600 seconds',
    })

    expect(mockToastError).toHaveBeenCalledTimes(1)
    expect(mockToastError).toHaveBeenCalledWith(
      'agentV2.agentDetail.configure.preview.errors.agentRunLimitExceeded',
      expect.objectContaining({
        description: expect.anything(),
        timeout: 0,
      }),
    )
    const toastDescription = mockToastError.mock.calls.at(0)?.[1]?.description
    render(<>{toastDescription}</>)

    const learnMoreLink = screen.getByRole('link', {
      name: 'agentV2.agentDetail.configure.rightPanel.learnMore',
    })
    expect(learnMoreLink).toHaveAttribute(
      'href',
      'https://docs.dify.ai/en/self-host/use-dify/build/new-agent/build#publish',
    )
    expect(learnMoreLink).toHaveAttribute('target', '_blank')
    expect(learnMoreLink).toHaveAttribute('rel', 'noopener noreferrer')
  })

  it('should show a dedicated error toast when an agent run reaches the model request limit', async () => {
    renderPreviewChat()

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    expect(
      callbacks.onUnhandledEvent({
        event: 'error',
        code: 'agent_run_limit_exceeded',
        status: 400,
        message: 'The next request would exceed the request_limit of 500',
      }),
    ).toEqual({
      conversationId: undefined,
      messageId: undefined,
      errorCode: 'agent_run_limit_exceeded',
      errorMessage: 'The next request would exceed the request_limit of 500',
    })

    expect(mockToastError).toHaveBeenCalledTimes(1)
    expect(mockToastError).toHaveBeenCalledWith(
      'agentV2.agentDetail.configure.preview.errors.agentModelRequestLimitExceeded',
      expect.objectContaining({
        description: expect.anything(),
        timeout: 0,
      }),
    )
  })

  it('should show the send button loading state while preparing a build run', async () => {
    let resolveSaveDraftBeforeRun: () => void = () => {}
    const saveDraftBeforeRun = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveSaveDraftBeforeRun = resolve
        }),
    )
    renderPreviewChat({
      sendButtonLabel: 'Start build',
      renderEmptyState: () => null,
      onSaveDraftBeforeRun: saveDraftBeforeRun,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    expect(saveDraftBeforeRun).toHaveBeenCalledTimes(1)
    await waitFor(() => {
      expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
        'data-send-button-loading',
        'true',
      )
    })
    expect(handleSendMock).not.toHaveBeenCalled()

    await act(async () => {
      resolveSaveDraftBeforeRun()
    })
    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
  })

  it('should not show the send button loading state while an icon send button prepares the run', async () => {
    const saveDraftBeforeRun = vi.fn(() => new Promise<void>(() => {}))
    renderPreviewChat({
      onSaveDraftBeforeRun: saveDraftBeforeRun,
    })

    await waitFor(() => expect(screen.getByRole('region', { name: 'chat' })).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    expect(saveDraftBeforeRun).toHaveBeenCalledTimes(1)
    await waitFor(() => {
      expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
        'data-send-button-loading',
        'false',
      )
    })
    expect(handleSendMock).not.toHaveBeenCalled()
  })

  it('should not show the send button loading state while an icon send button is responding', async () => {
    useChatMock.mockImplementationOnce(
      (
        _config: unknown,
        _formSettings: unknown,
        chatList: unknown[],
        stopCallback: (taskId: string) => void,
      ) => {
        stopCallbackRef.current = stopCallback

        return {
          chatList,
          setTargetMessageId: vi.fn(),
          isResponding: true,
          handleSend: handleSendMock,
          suggestedQuestions: [],
          handleStop: () => stopCallback('task-1'),
          handleAnnotationAdded: vi.fn(),
          handleAnnotationEdited: vi.fn(),
          handleAnnotationRemoved: vi.fn(),
        }
      },
    )

    renderPreviewChat()

    await waitFor(() => expect(screen.getByRole('region', { name: 'chat' })).toBeInTheDocument())

    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-send-button-loading',
      'false',
    )
  })

  it('should use the default send button after the first build message', async () => {
    const useChatWithExistingMessage = (
      _config: unknown,
      _formSettings: unknown,
      _chatList: unknown[],
      stopCallback: (taskId: string) => void,
    ) => {
      stopCallbackRef.current = stopCallback

      return {
        chatList: [
          {
            id: 'question-1',
            content: 'Build an agent',
            isAnswer: false,
          },
          {
            id: 'answer-1',
            content: 'Done',
            isAnswer: true,
          },
        ],
        setTargetMessageId: vi.fn(),
        isResponding: false,
        handleSend: handleSendMock,
        suggestedQuestions: [],
        handleStop: () => stopCallback('task-1'),
        handleAnnotationAdded: vi.fn(),
        handleAnnotationEdited: vi.fn(),
        handleAnnotationRemoved: vi.fn(),
      }
    }
    useChatMock
      .mockImplementationOnce(useChatWithExistingMessage)
      .mockImplementationOnce(useChatWithExistingMessage)
    renderPreviewChat({
      sendButtonLabel: 'Start build',
    })

    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-send-button-label',
      '',
    )
  })

  it('should sync the completed conversation history into the query cache', async () => {
    const conversationMessagesResponse = {
      data: [
        {
          id: 'message-after-send',
          conversation_id: 'conversation-1',
          query: 'hello',
          answer: 'hi',
          inputs: {},
          message: [],
          message_files: [],
          agent_thoughts: [
            {
              id: 'thought-with-answer',
              message_id: 'message-after-send',
              thought: '',
              answer: 'history thought answer',
              tool: '',
              tool_input: '',
              observation: '',
              position: 1,
            },
          ],
          feedbacks: [],
          answer_tokens: 1,
          message_tokens: 1,
          provider_response_latency: 1,
          status: 'success',
          from_source: 'console',
        },
      ],
    }
    chatMessagesGetMock.mockResolvedValue(conversationMessagesResponse)
    const { queryClient } = renderPreviewChat()

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    await callbacks.onGetConversationMessages('conversation-1')

    expect(
      queryClient.getQueryData(
        consoleQuery.agent.byAgentId.chatMessages.get.queryKey({
          input: {
            params: {
              agent_id: 'agent-1',
            },
            query: {
              conversation_id: 'conversation-1',
            },
          },
        }),
      ),
    ).toBe(conversationMessagesResponse)
  })

  it('should preserve historical agent thought answer when formatting chat history', async () => {
    chatMessagesGetMock.mockResolvedValue({
      data: [
        {
          id: 'message-with-thought-answer',
          conversation_id: 'conversation-1',
          query: 'hello',
          answer: '',
          inputs: {},
          message: [],
          message_files: [],
          agent_thoughts: [
            {
              id: 'thought-with-answer',
              message_id: 'message-with-thought-answer',
              thought: '',
              answer: 'history thought answer',
              tool: '',
              tool_input: '',
              observation: '',
              position: 1,
            },
          ],
          feedbacks: [],
          status: 'success',
          from_source: 'console',
        },
      ],
    })

    renderPreviewChat({
      conversationId: 'conversation-1',
    })

    await waitFor(() => {
      const formattedTree = useChatMock.mock.calls.find((call) => {
        const chatTree = call[2]
        return JSON.stringify(chatTree).includes('history thought answer')
      })?.[2]

      expect(formattedTree?.[0]?.children?.[0]?.agent_thoughts?.[0]).toEqual(
        expect.objectContaining({
          id: 'thought-with-answer',
          answer: 'history thought answer',
        }),
      )
    })
  })

  it('should preserve tool labels when formatting chat history', async () => {
    chatMessagesGetMock.mockResolvedValue({
      data: [
        {
          id: 'message-with-tool-label',
          conversation_id: 'conversation-1',
          query: 'run pwd',
          answer: '',
          inputs: {},
          message: [],
          message_files: [],
          agent_thoughts: [
            {
              id: 'thought-with-tool-label',
              message_id: 'message-with-tool-label',
              thought: '',
              answer: '',
              tool: 'shell_run',
              tool_input: 'pwd',
              tool_labels: {
                shell_run: {
                  en_US: 'Ran commands',
                  zh_Hans: '运行了命令',
                },
              },
              observation: '/workspace',
              position: 1,
            },
          ],
          feedbacks: [],
          status: 'success',
          from_source: 'console',
        },
      ],
    })

    renderPreviewChat({ conversationId: 'conversation-1' })

    await waitFor(() => {
      const formattedTree = useChatMock.mock.calls.find((call) => {
        const chatTree = call[2]
        return JSON.stringify(chatTree).includes('thought-with-tool-label')
      })?.[2]

      expect(formattedTree?.[0]?.children?.[0]?.agent_thoughts?.[0]?.tool_labels).toEqual({
        shell_run: {
          en_US: 'Ran commands',
          zh_Hans: '运行了命令',
        },
      })
    })
  })

  it('should notify the owner when a send settles with an error', async () => {
    const onSendInterrupted = vi.fn()
    renderPreviewChat({
      onSendInterrupted,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    act(() => {
      callbacks.onSendSettled(true)
    })

    expect(onSendInterrupted).toHaveBeenCalledTimes(1)
  })

  it('should notify the owner when stopping a responding send', async () => {
    const onSendInterrupted = vi.fn()
    renderPreviewChat({
      onSendInterrupted,
    })

    fireEvent.click(screen.getByRole('button', { name: 'stop' }))

    expect(onSendInterrupted).toHaveBeenCalledTimes(1)
    expect(stopPostMock).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
        task_id: 'task-1',
      },
    })
  })

  it('should stop the active SSE through the runtime controller', async () => {
    const controllerRef = createRef<AgentPreviewChatController>()
    renderPreviewChat({ controllerRef })

    await waitFor(() => expect(controllerRef.current).not.toBeNull())
    act(() => {
      controllerRef.current?.stop()
    })

    expect(stopPostMock).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
        task_id: 'task-1',
      },
    })
  })

  it('should notify the owner once when a stopped send later settles with an error', async () => {
    const onSendInterrupted = vi.fn()
    renderPreviewChat({
      onSendInterrupted,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    fireEvent.click(screen.getByRole('button', { name: 'stop' }))
    act(() => {
      callbacks.onSendSettled(true)
    })

    expect(onSendInterrupted).toHaveBeenCalledTimes(1)
  })

  it('should not send preview chat when draft save fails', async () => {
    const saveDraftBeforeRun = vi.fn().mockRejectedValue(new Error('save failed'))
    renderPreviewChat({
      onSaveDraftBeforeRun: saveDraftBeforeRun,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(saveDraftBeforeRun).toHaveBeenCalledTimes(1))
    await expect(sendResultRef.current).resolves.toBe(false)
    expect(handleSendMock).not.toHaveBeenCalled()
  })

  it('should send build chat with the debug build draft type', async () => {
    renderPreviewChat({
      draftType: 'debug_build',
      sendMessage: sendBuildChatMessage,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    expect(handleSendMock).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      expect.objectContaining({
        draft_type: 'debug_build',
      }),
      expect.any(Object),
    )
  })

  it('should keep prompt log action hidden in the build chat runtime', async () => {
    renderPreviewChat({
      draftType: 'debug_build',
    })

    await waitFor(() => expect(screen.getByRole('region', { name: 'chat' })).toBeInTheDocument())

    expect(screen.getByRole('region', { name: 'chat' })).toHaveAttribute(
      'data-show-prompt-log',
      'false',
    )
  })

  it('should hide the sandbox notice after the first send starts', async () => {
    renderPreviewChat({
      renderEmptyState: () => null,
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.preview.sandboxNotice'),
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'sandbox notice info' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => {
      expect(
        screen.queryByText('agentV2.agentDetail.configure.preview.sandboxNotice'),
      ).not.toBeInTheDocument()
    })
  })

  it('should hide only the sandbox notice infotip outside community edition', () => {
    mockConsoleState.deploymentEdition = 'CLOUD'

    renderPreviewChat({
      renderEmptyState: () => null,
    })

    expect(
      screen.getByText('agentV2.agentDetail.configure.preview.sandboxNotice'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'sandbox notice info' })).not.toBeInTheDocument()
  })

  it.each([
    ['Preview', undefined],
    ['Build', 'debug_build' as const],
  ])('should show the unconfigured warning in %s mode', (_mode, draftType) => {
    renderPreviewChat(
      {
        draftType,
        renderEmptyState: renderUnconfiguredEmptyState,
      },
      {
        prompt: '',
      },
    )

    expect(
      screen.getByText('agentV2.agentDetail.configure.preview.unconfiguredNotice'),
    ).toBeInTheDocument()
  })

  it.each([
    ['prompt', { prompt: 'You are helpful.' }],
    ['build note (config_note)', { configNote: 'Use the latest build context.' }],
    ['skill', { skills: [{ id: 'skill-1', name: 'Research' }] }],
    ['knowledge base', { knowledgeRetrievals: [{ id: 'retrieval-1', name: 'Docs' }] }],
    ['file', { files: [{ id: 'brief.md', icon: 'markdown' as const, name: 'brief.md' }] }],
    ['tool', { tools: [{ id: 'cli-1', kind: 'cli' as const, name: 'CLI' }] }],
    [
      'environment variable',
      {
        envVariables: [
          {
            id: 'env-1',
            key: 'API_KEY',
            scope: 'secret' as const,
            value: 'secret',
          },
        ],
      },
    ],
  ])('should hide the unconfigured warning when the agent has a %s', (_config, draft) => {
    renderPreviewChat(
      {
        renderEmptyState: renderUnconfiguredEmptyState,
      },
      {
        prompt: '',
        ...draft,
      },
    )

    expect(
      screen.queryByText('agentV2.agentDetail.configure.preview.unconfiguredNotice'),
    ).not.toBeInTheDocument()
  })

  it('should send build chat inputs from the prepared build draft snapshot', async () => {
    const saveDraftBeforeRun = vi.fn().mockResolvedValue({
      app_variables: [
        {
          name: 'city',
          type: 'text-input',
          default: 'Paris',
          required: true,
        },
      ],
      model: {
        model_provider: 'openai',
        model: 'gpt-4',
      },
      prompt: {
        system_prompt: 'Build draft prompt',
      },
    })
    renderPreviewChat({
      agentSoulConfig: {
        app_variables: [
          {
            name: 'city',
            type: 'text-input',
            default: 'London',
            required: true,
          },
        ],
      },
      draftType: 'debug_build',
      sendMessage: sendBuildChatMessage,
      onSaveDraftBeforeRun: saveDraftBeforeRun,
    })

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    expect(handleSendMock).toHaveBeenCalledWith(
      'agent/agent-1/chat-messages',
      expect.objectContaining({
        draft_type: 'debug_build',
        inputs: {
          city: 'Paris',
        },
        overrideInputsForm: [
          expect.objectContaining({
            variable: 'city',
            default: 'Paris',
          }),
        ],
      }),
      expect.any(Object),
    )
  })

  it('should keep the current chat session visible when a sent message creates a conversation', async () => {
    chatMessagesGetMock.mockReturnValue(new Promise(() => undefined))
    renderPreviewChatWithConversationHarness()

    fireEvent.click(screen.getByRole('button', { name: 'send' }))

    await waitFor(() => expect(handleSendMock).toHaveBeenCalledTimes(1))
    const callbacks = handleSendMock.mock.calls.at(0)?.[2]

    await act(async () => {
      callbacks.onConversationComplete('conversation-created-by-send')
    })

    expect(screen.getByRole('button', { name: 'send' })).toBeInTheDocument()
    expect(screen.getByText('sessionSent:yes')).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('should keep the reset command acknowledgement stable while clear chat is pending', async () => {
    const { renderHarness, rerender } = renderPreviewChatWithClearCommandHarness()

    await waitFor(() => expect(useChatMock).toHaveBeenCalled())
    const firstResetAcknowledgement = useChatMock.mock.calls.at(-1)?.[5]

    rerender(renderHarness('Message agent again'))

    await waitFor(() => expect(useChatMock.mock.calls.length).toBeGreaterThan(1))
    const secondResetAcknowledgement = useChatMock.mock.calls.at(-1)?.[5]

    expect(secondResetAcknowledgement).toBe(firstResetAcknowledgement)
  })

  it('should keep preview file upload disabled by default', async () => {
    renderPreviewChat()

    await waitFor(() => expect(useChatMock).toHaveBeenCalled())

    const config = useChatMock.mock.calls.at(-1)?.[0]
    expect(config.file_upload).toEqual(
      expect.objectContaining({
        enabled: false,
        allowed_file_upload_methods: [TransferMethod.local_file, TransferMethod.remote_url],
      }),
    )
  })

  it('should preserve the tool provider type in the preview runtime config', async () => {
    renderPreviewChat({
      agentSoulConfig: {
        tools: {
          dify_tools: [
            {
              provider_id: 'workflow-provider',
              provider_type: 'workflow',
              tool_name: 'search',
              credential_type: 'unauthorized',
            },
          ],
        },
      },
    })

    await waitFor(() => expect(useChatMock).toHaveBeenCalled())

    const config = useChatMock.mock.calls.at(-1)?.[0]
    expect(config.agent_mode).toEqual(
      expect.objectContaining({
        enabled: true,
        tools: [
          expect.objectContaining({
            provider_id: 'workflow-provider',
            provider_type: 'workflow',
            tool_name: 'search',
          }),
        ],
      }),
    )
  })

  it('should enable build chat file upload when chat features file upload is enabled', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(Response.json(createFileUploadConfigFixture()))
    renderPreviewChat({
      agentSoulConfig: {
        app_features: {
          file_upload: {
            enabled: true,
          },
        },
      },
    })

    await waitFor(() => expect(useChatMock).toHaveBeenCalled())

    const config = useChatMock.mock.calls.at(-1)?.[0]
    expect(config.file_upload).toEqual(
      expect.objectContaining({
        enabled: true,
        allowed_file_types: [SupportUploadFileTypes.image],
        allowed_file_upload_methods: [TransferMethod.local_file, TransferMethod.remote_url],
        number_limits: 3,
      }),
    )
    expect(config.file_upload.image).toEqual(
      expect.objectContaining({
        enabled: true,
        transfer_methods: [TransferMethod.local_file, TransferMethod.remote_url],
        number_limits: 3,
      }),
    )
  })
})
