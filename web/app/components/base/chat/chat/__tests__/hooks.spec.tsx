import type { ChatConfig, ChatItemInTree } from '../../types'
import type { ThoughtItem } from '../type'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { StreamCallbacks } from '@/service/event-stream'
import { act } from '@testing-library/react'
import { getFilePreviewKind } from '@/app/components/base/file-uploader/utils'
import { createMultiRoundTrace } from '@/app/components/workflow/__tests__/fixtures'
import { InputVarType, WorkflowRunningStatus } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { captureAppAccessScope, handleAppAccessError } from '@/features/app-access-error/state'
import { createHttpError } from '@/service/http-error'
import { renderHookWithConsoleQuery as renderHookWithoutRouter } from '@/test/console/render'
import {
  createHumanInputFormFixture,
  createWorkflowProcessFixture,
} from '@/test/fixtures/workflow-process'
import { createTestNavigation } from '@/test/navigation'
import { useChat } from '../hooks'

const testNavigation = createTestNavigation()
const renderHookWithConsoleQuery = <Result, Props = void>(
  callback: (props: Props) => Result,
  options?: Parameters<typeof renderHookWithoutRouter<Result, Props>>[1],
) => renderHookWithoutRouter(callback, { ...options, wrapper: testNavigation.NavigationProvider })

type SseTransportCall = (url: string, fetchOptions: unknown, otherOptions: unknown) => Promise<void>

const { sseGet, ssePost } = vi.hoisted(() => ({
  sseGet: vi.fn<SseTransportCall>(),
  ssePost: vi.fn<SseTransportCall>(),
}))

const streams = await vi.hoisted(async () => {
  const { createStreamRecorder } = await import('@/test/stream-recorder')
  return createStreamRecorder({ post: ssePost, get: sseGet })
})

vi.mock('@/service/event-stream', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/event-stream')>()),
  streamEvents: streams.streamEvents,
}))
vi.mock('@/service/workflow-events', () => ({
  workflowRunEventsRequest: streams.workflowRunEventsRequest,
}))

const audio = vi.hoisted(() => ({
  getAudioPlayer: vi.fn(),
  playAudioWithAudio: vi.fn(),
  resetMsgId: vi.fn(),
}))
vi.mock('@/app/components/base/audio-btn/audio.player.manager', () => ({
  AudioPlayerManager: { getInstance: () => audio },
}))

vi.mock('@/app/notifications', () => ({
  default: { notify: vi.fn() },
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
  },
}))

const createAbortControllerMock = () => {
  const controller = new AbortController()
  vi.spyOn(controller, 'abort')
  return controller
}
const createDeferred = <T,>() => {
  let resolve!: (value: T | PromiseLike<T>) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise
    reject = rejectPromise
  })
  return { promise, resolve, reject }
}
const createPausedChatTree = (): ChatItemInTree[] => [
  {
    id: 'q-1',
    content: 'query',
    isAnswer: false,
    children: [
      {
        id: 'm-1',
        content: '',
        isAnswer: true,
        workflow_run_id: 'wr-1',
        humanInputFormDataList: [createHumanInputFormFixture({ node_id: 'human-1' })],
        workflowProcess: createWorkflowProcessFixture({ status: WorkflowRunningStatus.Paused }),
        siblingIndex: 0,
      },
    ],
  },
]

type HookCallbacks = {
  getAbortController: (abortController: AbortController) => void
  onCompleted: (hasError?: boolean, errorMessage?: string) => Promise<void> | void
  onData: (message: string, isFirstMessage: boolean, moreInfo: Record<string, unknown>) => void
  onThought: (thought: Record<string, unknown>) => void
  onFile: (file: Record<string, unknown>) => void
  onMessageEnd: (messageEnd: Record<string, unknown>) => void
  onMessageReplace: (messageReplace: Record<string, unknown>) => void
  onError: (...args: unknown[]) => void
  onWorkflowStarted: (workflowStarted: Record<string, unknown>) => void
  onWorkflowFinished: (workflowFinished: Record<string, unknown>) => void
  onNodeStarted: (nodeStarted: Record<string, unknown>) => void
  onNodeFinished: (nodeFinished: Record<string, unknown>) => void
  onIterationStart: (iterationStarted: Record<string, unknown>) => void
  onIterationFinish: (iterationFinished: Record<string, unknown>) => void
  onLoopStart: (loopStarted: Record<string, unknown>) => void
  onLoopFinish: (loopFinished: Record<string, unknown>) => void
  onHumanInputRequired: (required: Record<string, unknown>) => void
  onAgentLog: (agentLog: { data: Record<string, unknown> }) => void
  onAgentCall: NonNullable<StreamCallbacks['onAgentCall']>
  onHumanInputFormFilled: (filled: Record<string, unknown>) => void
  onHumanInputFormTimeout: (timeout: Record<string, unknown>) => void
  onWorkflowPaused: (workflowPaused: Record<string, unknown>) => void
  onTTSChunk: (messageId: string, audio: string, audioType?: string) => void
  onTTSEnd: (messageId: string, audio: string) => void
  onReasoning: (chunk: {
    data: { message_id?: string; reasoning: string; node_id?: string; is_final?: boolean }
  }) => void
}

const createToolThought = (id: string, overrides: Partial<ThoughtItem> = {}): ThoughtItem => ({
  id,
  tool: 'create',
  thought: '',
  tool_input: '{}',
  message_id: 'm-1',
  conversation_id: 'c-1',
  observation: '',
  position: 1,
  ...overrides,
})

describe('useChat', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    window.history.replaceState({}, '', '/')
    captureAppAccessScope()
    vi.mocked(ssePost).mockReset().mockResolvedValue(undefined)
    vi.mocked(sseGet).mockReset().mockResolvedValue(undefined)
    audio.getAudioPlayer
      .mockReset()
      .mockReturnValue({ playAudioWithAudio: audio.playAudioWithAudio })
    testNavigation.navigate('/', { params: {} })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('should initialize with opening statement and suggested questions', () => {
    const config = {
      opening_statement: 'Hello {{name}}',
      suggested_questions: ['One', 'Two'],
    }
    const formSettings = {
      inputs: { name: 'Alice' },
      inputsForm: [],
    }
    const { result } = renderHookWithConsoleQuery(() => useChat(config as ChatConfig, formSettings))

    expect(result.current.chatList).toHaveLength(1)
    expect(result.current.chatList[0]!.content).toBe('Hello Alice')
    expect(result.current.chatList[0]!.suggestedQuestions).toEqual(['One', 'Two'])
  })

  it('should update existing opening statement suggested questions using processed values', () => {
    const config = {
      opening_statement: 'Hello {{name}}',
      suggested_questions: ['Ask {{name}}'],
    }
    const formSettings = {
      inputs: { name: 'Bob' },
      inputsForm: [],
    }
    const prevChatTree = [
      {
        id: 'opening-statement',
        content: 'old',
        isAnswer: true,
        isOpeningStatement: true,
        suggestedQuestions: [],
      },
    ]

    const { result } = renderHookWithConsoleQuery(() =>
      useChat(config as ChatConfig, formSettings, prevChatTree),
    )

    expect(result.current.chatList[0]!.content).toBe('Hello Bob')
    expect(result.current.chatList[0]!.suggestedQuestions).toEqual(['Ask Bob'])
  })

  describe('opening statement updates', () => {
    it('preserves the opening statement and questions while streaming an answer', () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const config = {
        opening_statement: 'Welcome!',
        suggested_questions: ['Q1', 'Q2'],
      }
      const { result } = renderHookWithConsoleQuery(() => useChat(config as ChatConfig))

      act(() => {
        result.current.handleSend(streams.sender('url'), { query: 'hello' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
      })

      act(() => {
        callbacks.onData('chunk-1 ', true, {
          messageId: 'm-1',
          conversationId: 'c-1',
          taskId: 't-1',
        })
      })

      act(() => {
        callbacks.onData('chunk-2 ', false, { messageId: 'm-1' })
      })

      act(() => {
        callbacks.onData('chunk-3', false, { messageId: 'm-1' })
        callbacks.onMessageEnd({ metadata: { retriever_resources: [] } })
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
        callbacks.onCompleted()
      })
      expect(result.current.chatList.filter((item) => item.isOpeningStatement)).toEqual([
        expect.objectContaining({
          content: 'Welcome!',
          suggestedQuestions: ['Q1', 'Q2'],
        }),
      ])
      expect(result.current.chatList.at(-1)!.content).toBe('chunk-1 chunk-2 chunk-3')
    })

    it('updates the opening statement and questions when user inputs change', () => {
      const config = {
        opening_statement: 'Hello {{name}}',
        suggested_questions: ['Ask {{name}}'],
      }

      const { result, rerender } = renderHookWithConsoleQuery(
        ({ fs }) => useChat(config as ChatConfig, fs),
        {
          initialProps: { fs: { inputs: { name: 'Alice' }, inputsForm: [] } },
        },
      )

      rerender({ fs: { inputs: { name: 'Bob' }, inputsForm: [] } })

      const after = result.current.chatList[0]
      expect(after!.content).toBe('Hello Bob')
      expect(after!.suggestedQuestions).toEqual(['Ask Bob'])
    })
  })

  describe('handleSend', () => {
    it('should complete with the conversation id from message_end', async () => {
      let callbacks: HookCallbacks
      const onGetConversationMessages = vi.fn().mockResolvedValue({ data: [] })
      const onConversationComplete = vi.fn()
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, undefined, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'preview message' },
          {
            onGetConversationMessages,
            onConversationComplete,
          },
        )
      })

      await act(async () => {
        callbacks.onMessageEnd({
          id: 'preview-message',
          conversation_id: 'preview-conversation',
          metadata: {},
        })
        await callbacks.onCompleted()
      })

      expect(onGetConversationMessages).toHaveBeenCalledWith(
        'preview-conversation',
        expect.any(Function),
      )
      expect(onConversationComplete).toHaveBeenCalledWith('preview-conversation', undefined)
    })

    it('should send with the latest externally selected conversation', () => {
      const { result, rerender } = renderHookWithConsoleQuery(
        ({ conversationId }) =>
          useChat(undefined, undefined, undefined, undefined, undefined, undefined, conversationId),
        {
          initialProps: {
            conversationId: 'build-conversation',
          },
        },
      )

      rerender({
        conversationId: 'preview-conversation',
      })

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'preview message' }, {})
      })

      expect(ssePost).toHaveBeenCalledWith(
        'test-url',
        expect.objectContaining({
          body: expect.objectContaining({
            conversation_id: 'preview-conversation',
          }),
        }),
        expect.any(Object),
      )
    })

    it('should not reuse a previous conversation when the selected session has no id', () => {
      const initialProps: { conversationId?: string } = {
        conversationId: 'build-conversation',
      }
      const { result, rerender } = renderHookWithConsoleQuery(
        ({ conversationId }: { conversationId?: string }) =>
          useChat(undefined, undefined, undefined, undefined, undefined, undefined, conversationId),
        {
          initialProps,
        },
      )

      rerender({
        conversationId: undefined,
      })

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'new preview message' }, {})
      })

      expect(ssePost).toHaveBeenCalledWith(
        'test-url',
        expect.objectContaining({
          body: expect.objectContaining({
            conversation_id: '',
          }),
        }),
        expect.any(Object),
      )
    })

    it('should block send if already responding', async () => {
      const { result } = renderHookWithConsoleQuery(() => useChat())

      let sendResult1: boolean | void = true
      let sendResult2: boolean | void = true

      await act(async () => {
        sendResult1 = await result.current.handleSend(streams.sender('url'), { query: 'test1' }, {})
        sendResult2 = await result.current.handleSend(streams.sender('url'), { query: 'test2' }, {})
      })

      expect(sendResult1).toBe(true)
      expect(sendResult2).toBe(false)
      expect(ssePost).toHaveBeenCalledTimes(1)
    })

    it('should call ssePost and handle data correctly on success', async () => {
      let callbacks: HookCallbacks
      const onNotifyError = vi.fn()

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'hello' }, { onNotifyError })
      })

      expect(ssePost).toHaveBeenCalledWith(
        'test-url',
        expect.any(Object),
        expect.objectContaining({ onNotifyError }),
      )
      expect(result.current.isResponding).toBe(true)

      // Simulate typical SSE lifecycle
      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        callbacks.onData('hi ', true, { messageId: 'm-1', conversationId: 'c-1', taskId: 't-1' })
        callbacks.onData('there', false, { messageId: 'm-1' })
        callbacks.onMessageEnd({ metadata: { retriever_resources: [] } })
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
        callbacks.onCompleted()
      })

      expect(result.current.isResponding).toBe(false)
      expect(result.current.chatList[1]!.content).toBe('hi there')
      expect(result.current.chatList[1]!.id).toBe('m-1')
    })

    it('should process inputs with the per-send input form override', () => {
      vi.mocked(ssePost).mockImplementation(async () => undefined)
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, {
          inputs: {},
          inputsForm: [
            {
              type: InputVarType.textInput,
              label: 'City',
              variable: 'city',
              required: true,
              hide: false,
            },
          ],
        }),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          {
            query: 'hello',
            inputs: {
              enabled: undefined,
            },
            overrideInputsForm: [
              {
                type: InputVarType.checkbox,
                label: 'Enabled',
                variable: 'enabled',
                required: true,
                hide: false,
              },
            ],
          },
          {},
        )
      })

      expect(ssePost).toHaveBeenCalledWith(
        'test-url',
        expect.objectContaining({
          body: expect.objectContaining({
            inputs: {
              enabled: false,
            },
          }),
        }),
        expect.any(Object),
      )
    })

    it('should settle a send once when the SSE stream errors', () => {
      let callbacks: HookCallbacks
      const onSendSettled = vi.fn()

      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'hello' },
          {
            onSendSettled,
          },
        )
      })

      act(() => {
        callbacks.onError()
        callbacks.onCompleted(true)
      })

      expect(result.current.isResponding).toBe(false)
      expect(onSendSettled).toHaveBeenCalledTimes(1)
      expect(onSendSettled).toHaveBeenCalledWith(true)
    })

    it('should handle onThought and different workflow events', async () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'agent test' }, {})
      })

      act(() => {
        // onWorkflowStarted
        callbacks.onWorkflowStarted({
          workflow_run_id: 'wr-1',
          task_id: 't-1',
          message_id: 'm-2',
          conversation_id: 'c-1',
        })

        // onNodeStarted
        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', title: 'Node 1' } })

        // onThought
        callbacks.onThought({
          id: 'th-1',
          message_id: 'm-2',
          thought: 'thinking...',
          message_files: [],
        })

        // onData appends to answer content, not agent thought.
        callbacks.onData(' detailed', false, { messageId: 'm-2' })

        // onThought (update same thought)
        callbacks.onThought({
          id: 'th-1',
          message_id: 'm-2',
          thought: 'thinking... detailed updated',
        })

        // onThought (new thought)
        callbacks.onThought({ id: 'th-2', message_id: 'm-2', thought: 'second thought' })

        // onNodeFinished
        callbacks.onNodeFinished({ data: { node_id: 'n-1', id: 'n-1', status: 'succeeded' } })

        // onIterationStart
        callbacks.onIterationStart({ data: { node_id: 'iter-1' } })

        // onIterationFinish
        callbacks.onIterationFinish({ data: { node_id: 'iter-1', status: 'succeeded' } })

        // onLoopStart
        callbacks.onLoopStart({ data: { node_id: 'loop-1' } })

        // onLoopFinish
        callbacks.onLoopFinish({ data: { node_id: 'loop-1', status: 'succeeded' } })

        // onWorkflowFinished
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })

        callbacks.onCompleted()
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.agent_thoughts).toHaveLength(2)
      expect(lastResponse!.agent_thoughts![0]!.thought).toBe('thinking... detailed updated')
      expect(lastResponse!.agent_thoughts![1]!.thought).toContain('second thought')
      expect(lastResponse!.workflowProcess?.tracing).toHaveLength(3) // node, iteration, loop
    })

    it('should fold workflow agent tool logs into the streamed answer on send', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'run tools' }, {})
      })

      const toolLog = (status: string, output = '') => ({
        task_id: 't-1',
        event: 'agent_log',
        data: {
          id: 'run-1:call-1',
          node_id: 'agent-node',
          node_execution_id: 'exec-1',
          parent_id: null,
          label: 'shell_run',
          error: null,
          status,
          data: {
            tool_call_id: 'call-1',
            tool_name: 'shell_run',
            tool_input: '{"command":"ls"}',
            tool_output: output,
            node_title: 'Agent',
          },
          metadata: { agent_node_version: '2', kind: 'tool' },
          children: [],
        },
      })

      act(() => {
        callbacks.onAgentLog(toolLog('started'))
      })

      let answer = result.current.chatList.at(-1)!
      expect(answer.workflowAgentActivities).toHaveLength(1)
      expect(answer.workflowAgentActivities![0]!.status).toBe('started')

      act(() => {
        callbacks.onAgentLog(toolLog('succeeded', 'a.txt'))
        callbacks.onData('final answer', true, { messageId: 'm-1' })
        callbacks.onMessageEnd({ metadata: { retriever_resources: [] } })
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
        callbacks.onCompleted()
      })

      answer = result.current.chatList.at(-1)!
      expect(answer.workflowAgentActivities).toHaveLength(1)
      expect(answer.workflowAgentActivities![0]!.status).toBe('succeeded')
      expect(answer.workflowAgentActivities![0]!.data.tool_output).toBe('a.txt')
      expect(answer.content).toBe('final answer')
    })

    it('should ignore agent logs from a superseded send request', async () => {
      const callbacksList: HookCallbacks[] = []
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacksList.push(options as HookCallbacks)
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      vi.useFakeTimers()
      try {
        act(() => {
          result.current.handleSend(streams.sender('test-url'), { query: 'first request' }, {})
        })
        await act(async () => {
          await callbacksList[0]!.onCompleted(true)
        })
        vi.setSystemTime(Date.now() + 1000)
        act(() => {
          result.current.handleSend(streams.sender('test-url'), { query: 'second request' }, {})
        })
      } finally {
        vi.useRealTimers()
      }

      const staleLog = {
        task_id: 't-1',
        event: 'agent_log',
        data: {
          id: 'run-1:call-1',
          node_id: 'agent-node',
          node_execution_id: 'exec-1',
          parent_id: null,
          label: 'shell_run',
          error: null,
          status: 'started',
          data: {
            tool_call_id: 'call-1',
            tool_name: 'shell_run',
            tool_input: '{}',
            tool_output: '',
            node_title: 'Agent',
          },
          metadata: { agent_node_version: '2', kind: 'tool' },
          children: [],
        },
      }

      act(() => {
        callbacksList[0]!.onAgentLog(staleLog)
      })

      expect(result.current.chatList.every((item) => !item.workflowAgentActivities?.length)).toBe(
        true,
      )

      act(() => {
        callbacksList[1]!.onAgentLog(staleLog)
      })

      const answers = result.current.chatList.filter((item) => item.isAnswer)
      expect(answers.at(-1)!.workflowAgentActivities).toHaveLength(1)
    })

    it('should merge each parallel tool result into the thought that called the tool', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'parallel tools' }, {})
      })

      act(() => {
        callbacks.onThought({ id: 'th-a', message_id: 'm-p', tool: 'tool_a', observation: '' })
        callbacks.onThought({ id: 'th-b', message_id: 'm-p', tool: 'tool_b', observation: '' })
        callbacks.onThought({
          id: 'th-a',
          message_id: 'm-p',
          tool: 'tool_a',
          observation: 'result a',
        })
        callbacks.onThought({
          id: 'th-b',
          message_id: 'm-p',
          tool: 'tool_b',
          observation: 'result b',
        })
      })

      expect(
        result.current.chatList[1]!.agent_thoughts!.map((thought) => [
          thought.id,
          thought.observation,
        ]),
      ).toEqual([
        ['th-a', 'result a'],
        ['th-b', 'result b'],
      ])
    })

    it('should merge each parallel tool result into its thought after a resumed stream', async () => {
      let initialCallbacks: HookCallbacks
      let resumedCallbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        initialCallbacks = options as HookCallbacks
      })
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        resumedCallbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'parallel tools after pause' },
          {},
        )
      })
      act(() => {
        initialCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-p', task_id: 't-p' })
        initialCallbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-p' } })
      })
      act(() => {
        resumedCallbacks.onThought({ id: 'th-a', tool: 'tool_a', observation: '' })
        resumedCallbacks.onFile({ id: 'file-a', type: 'document', url: 'result-a.pdf' })
        resumedCallbacks.onThought({ id: 'th-b', tool: 'tool_b', observation: '' })
        resumedCallbacks.onThought({
          id: 'th-a',
          tool: 'tool_a',
          observation: 'result a',
          message_files: ['file-a'],
        })
        resumedCallbacks.onThought({ id: 'th-b', tool: 'tool_b', observation: 'result b' })
      })

      const response = result.current.chatList[result.current.chatList.length - 1]
      expect(response!.agent_thoughts![0]!.message_files).toEqual([
        expect.objectContaining({ id: 'file-a', url: 'result-a.pdf' }),
      ])
      expect(response!.agent_thoughts!.map((thought) => [thought.id, thought.observation])).toEqual(
        [
          ['th-a', 'result a'],
          ['th-b', 'result b'],
        ],
      )
    })

    it('should handle human input forms, pauses, TTS, and message ends', async () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'human input test' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1', message_id: 'm-3' })

        // Human input required
        callbacks.onHumanInputRequired({ data: { form_id: 'form-n-human', node_id: 'n-human' } })
        callbacks.onHumanInputRequired({
          data: {
            form_id: 'form-n-human',
            node_id: 'n-human',
            updated: true,
            form_content: '{{#$output.answer#}}',
            inputs: [],
          },
        }) // update existing

        // setTimeout for timeout form
        callbacks.onHumanInputFormTimeout({
          data: { form_id: 'form-n-human', node_id: 'n-human', expiration_time: 123456 },
        })

        // Form filled
        callbacks.onHumanInputFormFilled({ data: { form_id: 'form-n-human', node_id: 'n-human' } })
        callbacks.onHumanInputFormFilled({
          data: { form_id: 'form-n-human2', node_id: 'n-human2' },
        }) // new one

        // onWorkflowPaused
        callbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } }) // should call sseGet

        // TTS
        callbacks.onTTSChunk('m-3', 'base64audio')
        callbacks.onTTSEnd('m-3', 'base64audio')

        // Message end with annotation and files
        callbacks.onMessageEnd({
          id: 'm-3',
          metadata: {
            annotation_reply: { id: 'anno-1', account: { id: 'admin-id', name: 'admin' } },
          },
        })
        callbacks.onMessageReplace({ answer: 'Replaced content' })

        callbacks.onError()
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.humanInputFormDataList).toHaveLength(0) // Removed when filled
      expect(lastResponse!.humanInputFilledFormDataList).toHaveLength(2)
      expect(lastResponse!.humanInputFilledFormDataList![0]).toEqual(
        expect.objectContaining({
          form_content: '{{#$output.answer#}}',
          inputs: [],
        }),
      )
      expect(sseGet).toHaveBeenCalled() // from workflowPaused
      expect(lastResponse!.annotation?.id).toBe('anno-1')
      expect(lastResponse!.content).toBe('Replaced content')
      expect(result.current.isResponding).toBe(false) // from onError
    })

    it('resumes a Loop with human input and keeps only the container in the summary', async () => {
      let initialCallbacks: HookCallbacks
      let resumedCallbacks: HookCallbacks
      const { container, events } = createMultiRoundTrace('loop')
      const child = events[0]!.data
      const form = createHumanInputFormFixture({ form_version: '2', node_id: child.node_id })
      const pauseReasons = [{ TYPE: 'human_input', node_id: child.node_id }]

      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        initialCallbacks = options as HookCallbacks
      })
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        resumedCallbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'human input test' }, {})
      })
      act(() => {
        initialCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        initialCallbacks.onLoopStart({ data: container })
        initialCallbacks.onNodeStarted({ data: { ...child, execution_metadata: null } })
        initialCallbacks.onHumanInputRequired({ workflow_run_id: 'wr-1', data: form })
        initialCallbacks.onWorkflowPaused({
          data: { workflow_run_id: 'wr-1', reasons: pauseReasons },
        })
      })
      await act(async () => {
        await initialCallbacks.onCompleted()
      })

      expect(result.current.isResponding).toBe(false)
      expect(result.current.chatList.at(-1)?.workflowProcess?.pauseReasons).toEqual(pauseReasons)
      expect(result.current.chatList.at(-1)?.humanInputFormDataList).toEqual([form])

      act(() => {
        resumedCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        resumedCallbacks.onNodeStarted({
          data: { ...container, id: 'persisted-loop-execution', execution_metadata: null },
        })
      })

      expect(result.current.isResponding).toBe(true)
      expect(result.current.chatList.at(-1)?.workflowProcess?.pauseReasons).toBeUndefined()

      act(() => {
        resumedCallbacks.onHumanInputFormFilled({
          data: { form_id: form.form_id, node_id: form.node_id, action_id: 'approve' },
        })
        events.slice(1).forEach(({ type, data }) => {
          const payload = { data: { ...data, execution_metadata: null } }
          if (type === 'started') resumedCallbacks.onNodeStarted(payload)
          else resumedCallbacks.onNodeFinished(payload)
        })
        resumedCallbacks.onLoopFinish({ data: container })
        resumedCallbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
      })
      const response = result.current.chatList.at(-1)
      expect(response?.workflowProcess?.pauseReasons).toBeUndefined()
      expect(response?.humanInputFormDataList).toEqual([])
      expect(response?.workflowProcess?.tracing).toEqual([
        expect.objectContaining({ node_id: container.node_id, status: 'succeeded' }),
      ])
    })

    it('should only allow submission after the continuation stream observes the pause', async () => {
      let postCallbacks: HookCallbacks
      let continuationCallbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        postCallbacks = options as HookCallbacks
      })
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        continuationCallbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'human input test' }, {})
        postCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        postCallbacks.onHumanInputRequired({
          workflow_run_id: 'wr-1',
          data: { form_id: 'form-human-1', node_id: 'human-1' },
        })
      })
      expect(sseGet).not.toHaveBeenCalled()

      let isReady: boolean | undefined
      const readyPromise = result.current
        .prepareHumanInputSubmission()
        .then((ready) => (isReady = ready))
      await act(async () => Promise.resolve())
      expect(isReady).toBeUndefined()

      act(() => {
        postCallbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })
      expect(sseGet).toHaveBeenCalledWith(
        '/workflow/wr-1/events?include_state_snapshot=true&continue_on_pause=true',
        expect.any(Object),
        expect.any(Object),
      )
      await act(async () => Promise.resolve())
      expect(isReady).toBeUndefined()

      act(() => {
        continuationCallbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })
      await act(async () => readyPromise)
      expect(isReady).toBe(true)
    })

    it('should register a new paused conversation without running final completion twice', async () => {
      let postCallbacks: HookCallbacks
      let continuationCallbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        postCallbacks = options as HookCallbacks
      })
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        continuationCallbacks = options as HookCallbacks
      })
      const onConversationComplete = vi.fn()
      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [
          {
            id: 'm-1',
            answer: 'completed answer',
            message: [],
            workflow_run_id: 'wr-1',
            inputs: {},
            query: 'human input test',
          },
        ],
      })
      const onGetSuggestedQuestions = vi.fn().mockResolvedValue({ data: ['Next question'] })
      const config = { suggested_questions_after_answer: { enabled: true } }

      const { result } = renderHookWithConsoleQuery(() => useChat(config as ChatConfig))
      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'human input test' },
          {
            onConversationComplete,
            onGetConversationMessages,
            onGetSuggestedQuestions,
          },
        )
        postCallbacks.onWorkflowStarted({
          workflow_run_id: 'wr-1',
          task_id: 't-1',
          conversation_id: 'c-1',
          message_id: 'm-1',
        })
        postCallbacks.onHumanInputRequired({
          workflow_run_id: 'wr-1',
          data: { form_id: 'form-human-1', node_id: 'human-1' },
        })
        postCallbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })

      await act(async () => {
        await postCallbacks.onCompleted()
      })

      expect(onConversationComplete).toHaveBeenCalledOnce()
      expect(onConversationComplete).toHaveBeenCalledWith('c-1', 'wr-1')
      expect(onGetConversationMessages).not.toHaveBeenCalled()
      expect(onGetSuggestedQuestions).not.toHaveBeenCalled()

      await act(async () => {
        continuationCallbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
        continuationCallbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
        await continuationCallbacks.onCompleted()
      })

      expect(onConversationComplete).toHaveBeenCalledOnce()
      expect(onGetConversationMessages).toHaveBeenCalledOnce()
      expect(onGetSuggestedQuestions).toHaveBeenCalledOnce()
    })

    it('should reject a pending form submission if the initial stream fails before pausing', async () => {
      let postCallbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        postCallbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'human input test' }, {})
        postCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        postCallbacks.onNodeStarted({ data: { node_id: 'human-1', id: 'human-1' } })
        postCallbacks.onHumanInputRequired({
          workflow_run_id: 'wr-1',
          data: { form_id: 'form-human-1', node_id: 'human-1' },
        })
      })

      const readyPromise = result.current.prepareHumanInputSubmission()
      await act(async () => Promise.resolve())
      expect(result.current.chatList[1]!.humanInputFormDataList).toHaveLength(1)

      act(() => {
        postCallbacks.onError('stream failed')
      })

      await expect(readyPromise).resolves.toBe(false)
      expect(result.current.chatList[1]!.humanInputFormDataList).toHaveLength(0)
      expect(result.current.isResponding).toBe(false)
    })

    // spec: webapp-runtime-and-conversations/legacy-agent-tool-attachments-remain-available-when-the-tool-step-completes
    it('keeps the tool attachment and answer when a thought update carries file IDs', () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'file test' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1', message_id: 'm-4' })
        callbacks.onFile({ id: 'f-1', type: 'image', url: 'img.png' })

        // agent thought file
        callbacks.onThought({ id: 'th-1', message_id: 'm-4', thought: 'thinking' })
        callbacks.onFile({
          id: 'f-2',
          type: 'document',
          url: 'doc.pdf',
          transferMethod: 'local_file',
        })
        callbacks.onThought({
          id: 'th-1',
          message_id: 'm-4',
          observation: 'Generated a file',
          message_files: ['missing-file', 'f-2'],
        })
        callbacks.onThought({
          id: 'th-2',
          message_id: 'm-4',
          thought: 'Here is your file.',
          message_files: ['unresolved-file'],
        })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.message_files).toEqual([
        expect.objectContaining({ id: 'f-1', url: 'img.png' }),
      ])
      expect(lastResponse!.agent_thoughts).toEqual([
        expect.objectContaining({
          observation: 'Generated a file',
          message_files: [expect.objectContaining({ id: 'f-2', url: 'doc.pdf' })],
        }),
        expect.objectContaining({
          thought: 'Here is your file.',
          message_files: [],
        }),
      ])
    })

    it.each([
      { stream: 'send', isNewAgent: false },
      { stream: 'send', isNewAgent: true },
      { stream: 'resume', isNewAgent: false },
      { stream: 'resume', isNewAgent: true },
    ])(
      'routes attachments to their parallel tool owner ($stream, isNewAgent=$isNewAgent)',
      async ({ stream, isNewAgent }) => {
        let callbacks: HookCallbacks
        if (stream === 'send') {
          vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
            callbacks = options as HookCallbacks
          })
        } else {
          vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
            callbacks = options as HookCallbacks
          })
        }
        const { result } = renderHookWithConsoleQuery(() =>
          useChat(
            undefined,
            undefined,
            stream === 'resume' ? createPausedChatTree() : undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            { isNewAgent },
          ),
        )
        const thoughtA = createToolThought('th-a')
        const thoughtB = createToolThought('th-b', { position: 2 })

        await act(async () => {
          if (stream === 'send')
            await result.current.handleSend(
              streams.sender('test-url'),
              { query: 'parallel files' },
              {},
            )
          else await result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
        })
        act(() => {
          callbacks.onThought(thoughtA)
          callbacks.onThought(thoughtB)
          callbacks.onThought({ ...thoughtA, message_files: ['mf-a', 'mf-a'] })
        })

        expect(result.current.chatList.at(-1)!.agent_thoughts![0]).toMatchObject({
          files: ['mf-a'],
          message_files: [],
        })

        act(() => {
          callbacks.onFile({ id: 'mf-a', type: 'document', url: 'report-a.pdf' })
          callbacks.onFile({ id: 'mf-a', type: 'document', url: 'report-a.pdf?sign=new' })
          // Legacy streams without thought file IDs attach to the latest tool first.
          callbacks.onFile({ id: 'mf-c', type: 'document', url: 'report-c.pdf' })
        })
        expect(result.current.chatList.at(-1)!.agent_thoughts![1]!.message_files).toEqual([
          expect.objectContaining({ id: 'mf-c' }),
        ])

        act(() => {
          // Ownership can arrive after the file, and later snapshots can omit it.
          callbacks.onThought({
            ...thoughtA,
            files: ['mf-c', 'mf-a', 'mf-c'],
            message_files: ['mf-a'],
            observation: 'Files saved',
          })
          callbacks.onThought({ ...thoughtA, message_files: [], observation: 'Complete' })
        })

        const response = result.current.chatList.at(-1)!
        const [savedThoughtA, savedThoughtB] = response.agent_thoughts!
        expect(savedThoughtA).toMatchObject({
          files: ['mf-a', 'mf-c'],
          observation: 'Complete',
          message_files: [
            expect.objectContaining({
              id: 'mf-a',
              url: 'report-a.pdf?sign=new',
              supportFileType: 'document',
            }),
            expect.objectContaining({
              id: 'mf-c',
              url: 'report-c.pdf',
              supportFileType: 'document',
            }),
          ],
        })
        expect(savedThoughtB!.message_files).toEqual([])
        expect(response.agent_response_parts).toEqual(
          isNewAgent
            ? [
                { type: 'thought', thought: savedThoughtA },
                { type: 'thought', thought: savedThoughtB },
              ]
            : undefined,
        )
      },
    )

    it('moves an earlier answer attachment to its thought when ownership arrives', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, undefined, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )

      await act(async () => {
        await result.current.handleSend(
          streams.sender('test-url'),
          { query: 'file before thought' },
          {},
        )
      })
      act(() => {
        callbacks.onFile({ id: 'mf-first', type: 'document', url: 'report.pdf' })
        callbacks.onFile({ id: 'mf-first', type: 'document', url: 'report.pdf?sign=new' })
      })

      expect(result.current.chatList.at(-1)!.message_files).toEqual([
        expect.objectContaining({ id: 'mf-first', url: 'report.pdf?sign=new' }),
      ])

      act(() => {
        callbacks.onThought({ ...createToolThought('th-a'), message_files: ['mf-first'] })
      })

      const response = result.current.chatList.at(-1)!
      expect(response.message_files).toEqual([])
      expect(response.agent_thoughts![0]).toMatchObject({
        files: ['mf-first'],
        message_files: [expect.objectContaining({ id: 'mf-first', url: 'report.pdf?sign=new' })],
      })
      expect(response.agent_response_parts).toEqual([
        { type: 'thought', thought: response.agent_thoughts![0] },
      ])
    })

    it('updates existing response thought parts when resuming without the new agent option', async () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })
      const thoughtA = createToolThought('th-a', { files: ['mf-a'] })
      const thoughtB = createToolThought('th-b', { position: 2 })
      const tree = createPausedChatTree()
      const answer = tree[0]!.children![0]!
      answer.agent_thoughts = [thoughtA, thoughtB]
      answer.agent_response_parts = [
        { type: 'thought', thought: thoughtA },
        { type: 'message', content: 'Working' },
        { type: 'thought', thought: thoughtB },
      ]
      const { result } = renderHookWithConsoleQuery(() => useChat(undefined, undefined, tree))

      await act(async () => {
        await result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
      })
      act(() => {
        callbacks.onFile({ id: 'mf-a', type: 'document', url: 'report.pdf' })
        callbacks.onThought({ ...thoughtA, observation: 'Complete' })
      })

      const response = result.current.chatList.at(-1)!
      expect(response.agent_thoughts![0]!.message_files).toEqual([
        expect.objectContaining({ id: 'mf-a', url: 'report.pdf' }),
      ])
      expect(response.agent_response_parts).toEqual([
        { type: 'thought', thought: response.agent_thoughts![0] },
        { type: 'message', content: 'Working' },
        { type: 'thought', thought: response.agent_thoughts![1] },
      ])
    })

    it('should retain the streamed answer and original settlement and report a failed history refresh', async () => {
      const historyError = new Response(null, { status: 503 })
      const onGetConversationMessages = vi.fn().mockRejectedValue(historyError)
      const onGetSuggestedQuestions = vi.fn()
      const onConversationComplete = vi.fn()
      const onSendSettled = vi.fn()
      const { result } = renderHookWithConsoleQuery(() =>
        useChat({
          suggested_questions_after_answer: { enabled: true },
        } as ChatConfig),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'test' },
          {
            onGetConversationMessages,
            onGetSuggestedQuestions,
            onConversationComplete,
            onSendSettled,
          },
        )
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onData('Streamed answer', true, {
          messageId: 'answer-1',
          conversationId: 'conversation-1',
        })
        await expect(callbacks.onCompleted()).resolves.toBeUndefined()
      })

      expect(result.current.chatList.at(-1)?.content).toBe('Streamed answer')
      expect(result.current.isResponding).toBe(false)
      expect(onGetSuggestedQuestions).not.toHaveBeenCalled()
      expect(onConversationComplete).not.toHaveBeenCalled()
      expect(onSendSettled).toHaveBeenCalledExactlyOnceWith(undefined)
      // A history refresh that fails outside the request layer still tells the user.
      expect(toast.error).toHaveBeenCalledExactlyOnceWith('requestErrors.generic.unknown')
    })

    it('shows the server reason on a failed answer and keeps the conversation the server created', async () => {
      const onConversationComplete = vi.fn()
      const onSendSettled = vi.fn()
      const { result } = renderHookWithConsoleQuery(() => useChat({} as ChatConfig))

      act(() => {
        result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'translate', conversation_id: '' },
          { onConversationComplete, onSendSettled },
        )
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onError('Provider is not installed.', 'invalid_param', {
          conversationId: 'conversation-1',
          messageId: 'answer-1',
        })
        await callbacks.onCompleted(true, 'Provider is not installed.')
      })

      expect(result.current.chatList.at(-1)).toMatchObject({
        id: 'answer-1',
        isError: true,
        errorMessage: 'Provider is not installed.',
      })
      expect(onConversationComplete).toHaveBeenCalledExactlyOnceWith('conversation-1', undefined)
      expect(onSendSettled).toHaveBeenCalledExactlyOnceWith(true)
    })

    it('does not hand over a conversation when the request fails before the server creates one', async () => {
      const onConversationComplete = vi.fn()
      const { result } = renderHookWithConsoleQuery(() => useChat({} as ChatConfig))

      act(() => {
        result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'translate' },
          { onConversationComplete },
        )
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onError('TypeError: Failed to fetch')
        await callbacks.onCompleted(true, 'TypeError: Failed to fetch')
      })

      // A browser failure has no server reason, so the answer keeps the generic one.
      expect(result.current.chatList.at(-1)?.isError).toBe(true)
      expect(result.current.chatList.at(-1)?.errorMessage).toBeUndefined()
      expect(onConversationComplete).not.toHaveBeenCalled()
    })

    it('keeps the generic reason when the stream breaks in the browser', async () => {
      const { result } = renderHookWithConsoleQuery(() => useChat({} as ChatConfig))

      act(() => {
        void result.current.handleSend(streams.sender('chat-messages'), { query: 'translate' }, {})
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onData('Partial', true, { messageId: 'answer-1', conversationId: 'c-1' })
        callbacks.onError('TypeError: network error', 'stream_read_error', {
          conversationId: 'c-1',
          messageId: 'answer-1',
        })
        await callbacks.onCompleted(true, 'TypeError: network error')
      })

      expect(result.current.chatList.at(-1)?.isError).toBe(true)
      expect(result.current.chatList.at(-1)?.errorMessage).toBeUndefined()
    })

    it('keeps the generic reason on a failed Agent answer', async () => {
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(
          {} as ChatConfig,
          undefined,
          undefined,
          undefined,
          undefined,
          undefined,
          undefined,
          { isNewAgent: true },
        ),
      )

      act(() => {
        result.current.handleSend(streams.sender('chat-messages'), { query: 'translate' }, {})
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      act(() => {
        callbacks.onError('SECRET provider detail', 'invalid_param', { messageId: 'answer-1' })
      })

      expect(result.current.chatList.at(-1)?.isError).toBe(true)
      expect(result.current.chatList.at(-1)?.errorMessage).toBeUndefined()
    })

    it('disconnects the previous Chatflow on unmount before a rejected stop request settles', async () => {
      const receipt = createDeferred<void>()
      const stop = vi.fn(() => receipt.promise)
      const { result, unmount } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, stop),
      )
      act(() => {
        void result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'translate' },
          { isPublicAPI: true },
        )
      })
      const callbacks = ssePost.mock.calls[0]![2] as HookCallbacks
      const controller = new AbortController()
      act(() => {
        callbacks.getAbortController(controller)
        callbacks.onWorkflowStarted({
          workflow_run_id: 'run',
          task_id: 'task',
          message_id: 'answer',
        })
        void result.current.handleStop()
      })
      expect(stop).toHaveBeenCalledWith('task')
      unmount()
      expect(controller.signal.aborted).toBe(true)
      await act(async () => receipt.reject(new Error('Stop rejected')))
      expect(toast.error).not.toHaveBeenCalled()
    })

    it('keeps the WebApp stream and task id available when a Chatflow stop fails', async () => {
      const stop = vi
        .fn()
        .mockRejectedValueOnce(new Error('Stop rejected'))
        .mockResolvedValue({ result: 'success' })
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, stop),
      )
      act(() => {
        void result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'translate' },
          { isPublicAPI: true },
        )
      })
      const callbacks = ssePost.mock.calls[0]![2] as HookCallbacks
      const controller = new AbortController()
      act(() => {
        callbacks.getAbortController(controller)
        callbacks.onWorkflowStarted({
          workflow_run_id: 'run',
          task_id: 'task',
          message_id: 'answer',
        })
        callbacks.onData('Partial', true, { messageId: 'answer' })
      })
      await act(async () => {
        await result.current.handleStop()
      })
      expect(toast.error).toHaveBeenCalledOnce()
      expect(controller.signal.aborted).toBe(false)
      expect(result.current.isResponding).toBe(true)
      act(() => callbacks.onData(' answer', false, { messageId: 'answer' }))
      expect(result.current.chatList.at(-1)).toMatchObject({
        content: 'Partial answer',
        workflowProcess: { status: 'running' },
      })
      await act(async () => {
        await result.current.handleStop()
      })
      expect(stop).toHaveBeenNthCalledWith(2, 'task')
      expect(result.current.chatList.at(-1)?.workflowProcess?.status).toBe('stop_unconfirmed')
      act(() => callbacks.onWorkflowFinished({ data: { status: 'stopped' } }))
      expect(result.current.chatList.at(-1)?.workflowProcess?.status).toBe('stopped')
    })

    it.each([
      { replay: false, status: 'stopped', nodeStatus: 'stopped' },
      { replay: true, status: 'stopped', nodeStatus: 'stopped' },
      { replay: true, status: 'partial-succeeded', nodeStatus: 'succeeded' },
    ])(
      'retains Chatflow output and traces until the server reports $status (replay=$replay)',
      async ({ replay, status, nodeStatus }) => {
        vi.useFakeTimers()
        try {
          const stop = vi.fn().mockResolvedValue({ result: 'success' })
          const { result } = renderHookWithConsoleQuery(() =>
            useChat(undefined, undefined, undefined, stop),
          )
          act(() => {
            void result.current.handleSend(
              streams.sender('chat-messages'),
              { query: 'translate' },
              { isPublicAPI: true },
            )
          })
          const callbacks = ssePost.mock.calls[0]![2] as HookCallbacks
          const controller = new AbortController()
          act(() => {
            callbacks.getAbortController(controller)
            callbacks.onWorkflowStarted({
              workflow_run_id: 'run',
              task_id: 'task',
              message_id: 'answer',
            })
            callbacks.onNodeStarted({
              data: { id: 'execution', node_id: 'agent', node_type: 'agent' },
            })
            callbacks.onData('Partial', true, {
              messageId: 'answer',
              conversationId: 'conversation',
            })
          })
          await act(async () => {
            await result.current.handleStop()
          })
          expect(stop).toHaveBeenCalledExactlyOnceWith('task')
          expect(result.current.isResponding).toBe(false)
          expect(result.current.chatList.at(-1)?.workflowProcess).toMatchObject({
            status: 'stop_unconfirmed',
            tracing: [{ id: 'execution', status: 'stop_unconfirmed' }],
          })
          expect(controller.signal.aborted).toBe(false)
          if (replay) {
            await act(async () => {
              await callbacks.onCompleted()
              await vi.advanceTimersByTimeAsync(1500)
            })
          }
          const replayRequest = [
            '/workflow/run/events?include_state_snapshot=true&continue_on_pause=true',
            expect.any(Object),
            expect.objectContaining({ isPublicAPI: true }),
          ]
          expect(sseGet.mock.calls).toEqual(replay ? [replayRequest] : [])
          const terminal = replay ? (sseGet.mock.calls[0]![2] as HookCallbacks) : callbacks
          await act(async () => {
            terminal.onWorkflowFinished({
              workflow_run_id: 'run',
              data: {
                id: 'run',
                status,
                error: status === 'stopped' ? 'User requested stop' : undefined,
              },
            })
            if (!replay) await callbacks.onCompleted()
            await vi.advanceTimersByTimeAsync(5000)
          })
          expect(sseGet).toHaveBeenCalledTimes(replay ? 1 : 0)
          expect(controller.signal.aborted).toBe(true)
          expect(result.current.chatList.at(-1)).toMatchObject({
            content: 'Partial',
            workflowProcess: {
              status,
              tracing: [{ id: 'execution', status: nodeStatus }],
            },
          })
        } finally {
          vi.useRealTimers()
        }
      },
    )

    it.each(['send', 'resume', 'history'])(
      'does not suggest questions once the server confirms a stop via %s',
      async (source) => {
        const onGetSuggestedQuestions = vi.fn().mockResolvedValue({ data: ['Try again?'] })
        const onConversationComplete = vi.fn()
        const history = source === 'resume' ? createPausedChatTree() : undefined
        const { result } = renderHookWithConsoleQuery(() =>
          useChat(
            { suggested_questions_after_answer: { enabled: true } } as ChatConfig,
            undefined,
            history,
          ),
        )
        const options = { onGetSuggestedQuestions, onConversationComplete, isPublicAPI: true }
        act(() => {
          if (source === 'resume') {
            void result.current.handleResume('m-1', 'wr-1', options)
          } else {
            void result.current.handleSend(
              streams.sender('chat-messages'),
              { query: 'translate' },
              {
                ...options,
                onGetConversationMessages:
                  source === 'history'
                    ? async () => ({
                        data: [{ id: 'm-1', answer: 'Partial', status: 'stopped' }],
                      })
                    : undefined,
              },
            )
          }
        })
        const stream = source === 'resume' ? sseGet : ssePost
        const callbacks = vi.mocked(stream).mock.calls[0]![2] as HookCallbacks
        await act(async () => {
          callbacks.onWorkflowStarted({
            workflow_run_id: 'wr-1',
            task_id: 't-1',
            message_id: 'm-1',
          })
          callbacks.onData('Partial', true, { messageId: 'm-1', conversationId: 'c-1' })
          if (source !== 'history') callbacks.onWorkflowFinished({ data: { status: 'stopped' } })
          await callbacks.onCompleted()
        })
        expect(onConversationComplete).toHaveBeenCalledOnce()
        expect(onGetSuggestedQuestions).not.toHaveBeenCalled()
        expect(result.current.suggestedQuestions).toEqual([])
      },
    )

    it('does not mark a stopped answer as failed', async () => {
      const { result } = renderHookWithConsoleQuery(() => useChat({} as ChatConfig))

      act(() => {
        result.current.handleSend(streams.sender('chat-messages'), { query: 'translate' }, {})
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onData('Partial', true, { messageId: 'answer-1', conversationId: 'c-1' })
        await result.current.handleStop()
        callbacks.onError('AbortError: The user aborted a request.')
      })

      expect(result.current.chatList.at(-1)?.isError).toBeFalsy()
      expect(result.current.chatList.at(-1)?.errorMessage).toBeUndefined()
    })

    it('reports a failed history refresh request with its server message', async () => {
      const onGetConversationMessages = vi
        .fn()
        .mockRejectedValue(
          createHttpError(
            { status: 429, statusText: '', headers: new Headers() },
            { message: 'Too many requests' },
          ),
        )
      const { result } = renderHookWithConsoleQuery(() =>
        useChat({ suggested_questions_after_answer: { enabled: true } } as ChatConfig),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'test' },
          { onGetConversationMessages, onGetSuggestedQuestions: vi.fn() },
        )
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onData('Streamed answer', true, {
          messageId: 'answer-1',
          conversationId: 'conversation-1',
        })
        await callbacks.onCompleted()
      })

      expect(result.current.chatList.at(-1)?.content).toBe('Streamed answer')
      expect(toast.error).toHaveBeenCalledExactlyOnceWith('Too many requests')
    })

    it.each(['denied', 'navigation', 'new request', 'stop', 'unmount'] as const)(
      'should ignore history results after %s',
      async (transition) => {
        window.history.replaceState({}, '', '/agent/history-test')
        const scope = captureAppAccessScope()
        const history = createDeferred<unknown>()
        const onGetConversationMessages = vi.fn(() => history.promise)
        const onGetSuggestedQuestions = vi.fn()
        const onConversationComplete = vi.fn()
        const onSendSettled = vi.fn()
        const { result, unmount } = renderHookWithConsoleQuery(() =>
          useChat(
            { suggested_questions_after_answer: { enabled: true } } as ChatConfig,
            undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            { isNewAgent: true },
          ),
        )

        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'test' },
            {
              isPublicAPI: true,
              onGetConversationMessages,
              onGetSuggestedQuestions,
              onConversationComplete,
              onSendSettled,
            },
          )
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        let completion: ReturnType<HookCallbacks['onCompleted']>
        act(() => {
          callbacks.onData('Streamed answer', true, {
            messageId: 'answer-1',
            conversationId: 'conversation-1',
          })
          completion = callbacks.onCompleted()
        })
        expect(onGetConversationMessages).toHaveBeenCalledOnce()

        act(() => {
          if (transition === 'navigation') window.history.replaceState({}, '', '/agent/another-app')
          if (transition === 'new request')
            result.current.handleSend(
              streams.sender('chat-messages'),
              { query: 'next question' },
              { isPublicAPI: true },
            )
          if (transition === 'stop') result.current.handleStop()
          if (transition === 'unmount') unmount()
          if (transition === 'denied')
            handleAppAccessError(403, { code: 'ip_access_denied' }, scope)
        })
        const chatListBeforeHistory = result.current.chatList
        await act(async () => {
          history.resolve({ data: [{ id: 'answer-1', answer: 'Late history answer' }] })
          await completion
        })

        expect(result.current.chatList).toEqual(chatListBeforeHistory)
        expect(onGetSuggestedQuestions).not.toHaveBeenCalled()
        expect(onConversationComplete).not.toHaveBeenCalled()
        expect(onSendSettled).not.toHaveBeenCalled()
        expect(toast.error).not.toHaveBeenCalled()
      },
    )

    it.each(['denied', 'navigation', 'unmount'] as const)(
      'should consume history rejection after %s without completion callbacks',
      async (transition) => {
        window.history.replaceState({}, '', '/agent/history-rejection')
        const scope = captureAppAccessScope()
        const history = createDeferred<unknown>()
        const onGetSuggestedQuestions = vi.fn()
        const onConversationComplete = vi.fn()
        const onSendSettled = vi.fn()
        const { result, unmount } = renderHookWithConsoleQuery(() => useChat())
        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'test' },
            {
              isPublicAPI: true,
              onGetConversationMessages: () => history.promise,
              onGetSuggestedQuestions,
              onConversationComplete,
              onSendSettled,
            },
          )
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        let completion: ReturnType<HookCallbacks['onCompleted']>
        act(() => {
          callbacks.onData('Streamed answer', true, {
            messageId: 'answer-1',
            conversationId: 'conversation-1',
          })
          completion = callbacks.onCompleted()
        })

        await act(async () => {
          const error = new Response(null, { status: transition === 'denied' ? 403 : 503 })
          if (transition === 'denied')
            handleAppAccessError(403, { code: 'ip_access_denied' }, scope, error)
          if (transition === 'navigation') window.history.replaceState({}, '', '/chat/another-app')
          if (transition === 'unmount') unmount()
          history.reject(error)
          await expect(completion).resolves.toBeUndefined()
        })

        expect(result.current.chatList.at(-1)?.content).toBe('Streamed answer')
        expect(onGetSuggestedQuestions).not.toHaveBeenCalled()
        expect(onConversationComplete).not.toHaveBeenCalled()
        expect(onSendSettled).not.toHaveBeenCalled()
        expect(toast.error).not.toHaveBeenCalled()
      },
    )

    it.each(['resolve', 'reject'] as const)(
      'should ignore a suggested question %s after navigation',
      async (outcome) => {
        window.history.replaceState({}, '', '/agent/suggestions-test')
        const suggestions = createDeferred<unknown>()
        const onSendSettled = vi.fn()
        const { result } = renderHookWithConsoleQuery(() =>
          useChat({
            suggested_questions_after_answer: { enabled: true },
          } as ChatConfig),
        )
        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'test' },
            {
              isPublicAPI: true,
              onGetSuggestedQuestions: () => suggestions.promise,
              onSendSettled,
            },
          )
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        let completion: ReturnType<HookCallbacks['onCompleted']>
        act(() => {
          callbacks.onData('Streamed answer', true, {
            messageId: 'answer-1',
            conversationId: 'conversation-1',
          })
          completion = callbacks.onCompleted()
        })
        await act(async () => {
          window.history.replaceState({}, '', '/agent/another-app')
          if (outcome === 'resolve') suggestions.resolve({ data: ['Late suggestion'] })
          else suggestions.reject(new Error('Late failure'))
          await completion
        })

        expect(result.current.suggestedQuestions).toEqual([])
        expect(onSendSettled).not.toHaveBeenCalled()
      },
    )

    it.each([
      ['UTC', '10:00 AM'],
      ['Asia/Shanghai', '06:00 PM'],
    ])(
      'loads completed history and suggestions with message time in %s',
      async (timezone, expectedTime) => {
        let callbacks: HookCallbacks

        vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
          callbacks = options as HookCallbacks
        })

        const onGetConversationMessages = vi.fn().mockResolvedValue({
          data: [
            {
              id: 'm-5',
              answer: 'Updated answer from history',
              message: [{ role: 'user', text: 'hi' }],
              message_files: [{ id: 'assistant-file', belongs_to: 'assistant' }],
              created_at: Date.parse('2024-01-01T10:00:00Z') / 1000,
              answer_tokens: 10,
              message_tokens: 5,
              provider_response_latency: 0.5,
              workflow_run_id: 'workflow-run-from-history',
              inputs: {},
              query: 'hi',
            },
          ],
        })

        const onGetSuggestedQuestions = vi.fn().mockResolvedValue({
          data: ['Suggested 1', 'Suggested 2'],
        })

        const onConversationComplete = vi.fn()

        const config = {
          suggested_questions_after_answer: { enabled: true },
        }

        const { result } = renderHookWithConsoleQuery(() =>
          useChat(
            config as ChatConfig,
            undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            undefined,
            { timezone },
          ),
        )

        act(() => {
          result.current.handleSend(
            streams.sender('test-url'),
            { query: 'fetch test' },
            {
              onGetConversationMessages,
              onGetSuggestedQuestions,
              onConversationComplete,
            },
          )
        })

        await act(async () => {
          // Setup state needed for completed handlers
          callbacks.onData(' data', true, { messageId: 'm-5', conversationId: 'c-1' })

          await callbacks.onCompleted()
        })

        expect(onGetConversationMessages).toHaveBeenCalledWith('c-1', expect.any(Function))
        expect(onGetSuggestedQuestions).toHaveBeenCalledWith('m-5', expect.any(Function))
        expect(onConversationComplete).toHaveBeenCalledWith('c-1', 'workflow-run-from-history')

        const updatedResponse = result.current.chatList[1]
        expect(updatedResponse!.content).toBe('Updated answer from history')
        expect(updatedResponse!.more?.time).toBe(expectedTime)
        expect(result.current.suggestedQuestions).toEqual(['Suggested 1', 'Suggested 2'])
      },
    )

    it('should early return onCompleted if hasError is true', async () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const onConversationComplete = vi.fn()

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'error test' },
          {
            onConversationComplete,
          },
        )
      })

      act(() => {
        callbacks.onCompleted(true) // hasError = true
      })

      expect(onConversationComplete).not.toHaveBeenCalled()
      expect(result.current.isResponding).toBe(false)
    })
    it('should handle complex tracing events (onNodeStarted, onIterationStart, onLoopStart) properly', async () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'trace test' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', title: 'Node 1' } })

        // Try updating existing node
        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', title: 'Node 1 Updated' } })

        // Start an iteration
        callbacks.onIterationStart({
          data: { node_id: 'iter-1', execution_metadata: { parallel_id: 'p-1' } },
        })
        // Finish iteration
        callbacks.onIterationFinish({
          data: {
            node_id: 'iter-1',
            execution_metadata: { parallel_id: 'p-1' },
            status: 'succeeded',
          },
        })

        // Start a loop
        callbacks.onLoopStart({ data: { node_id: 'loop-1' } })
        // Finish loop
        callbacks.onLoopFinish({ data: { node_id: 'loop-1', status: 'succeeded' } })

        // Finish node
        callbacks.onNodeFinished({ data: { id: 'n-1' } })

        // workflow finished updates status
        callbacks.onWorkflowFinished({ data: { status: 'failed' } })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.workflowProcess?.tracing).toEqual([
        expect.objectContaining({ id: 'n-1' }),
        expect.objectContaining({
          node_id: 'iter-1',
          execution_metadata: { parallel_id: 'p-1' },
          status: 'succeeded',
        }),
        expect.objectContaining({ node_id: 'loop-1', status: 'succeeded' }),
      ])
      expect(lastResponse!.workflowProcess?.status).toBe('failed')
    })

    it('should handle early exits in tracing events during iteration or loop', async () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-3',
              content: 'initial',
              isAnswer: true,
              workflowProcess: { status: 'running', tracing: [] }, // Provide existing tracking
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      // Simulate resume which triggers another handleSend essentially (if we test via callbacks directly)
      act(() => {
        // Just directly injecting callbacks using mocked sseGet/ssePost isn't needed here, we can just do handleSend and watch the new message
        result.current.handleSend(streams.sender('test-url'), { query: 'early-trace' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        // Ignore node starts/finishes if iteration_id is present
        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', iteration_id: 'iter-1' } })
        callbacks.onNodeFinished({ data: { id: 'n-1', iteration_id: 'iter-1' } })
      })

      const traceLen1 =
        result.current.chatList[result.current.chatList.length - 1]!.workflowProcess?.tracing
          ?.length
      expect(traceLen1).toBe(0) // None added due to iteration early hits
    })

    it('should store workflow finished error on workflow process state', async () => {
      let callbacks: HookCallbacks

      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'failed workflow' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-err', task_id: 't-err' })
        callbacks.onWorkflowFinished({ data: { status: 'failed', error: 'Invalid upload file' } })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.workflowProcess?.status).toBe('failed')
      expect(lastResponse!.workflowProcess?.error).toBe('Invalid upload file')
    })

    it('should insert and then replace child QA when sending with parent_message_id', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-root',
          content: 'root question',
          isAnswer: false,
          children: [
            {
              id: 'a-root',
              content: 'root answer',
              isAnswer: true,
              siblingIndex: 0,
              children: [],
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'child question', parent_message_id: 'a-root' },
          {},
        )
      })

      act(() => {
        callbacks.onData('child answer', true, {
          messageId: 'm-child',
          conversationId: 'c-child',
          taskId: 't-child',
        })
      })

      expect(result.current.chatList.some((item) => item.id === 'question-m-child')).toBe(true)
      expect(result.current.chatList.some((item) => item.id === 'm-child')).toBe(true)
      expect(result.current.chatList[result.current.chatList.length - 1]!.content).toBe(
        'child answer',
      )
    })

    it('should strip local file urls before sending payload', () => {
      const localFile = {
        id: 'f-local',
        type: 'image/png',
        transferMethod: 'local_file',
        uploadedId: 'uploaded-local',
        supportFileType: 'image',
        progress: 100,
        name: 'local.png',
        url: 'blob:local',
        size: 123,
      }
      const remoteFile = {
        id: 'f-remote',
        type: 'image/png',
        transferMethod: 'remote_url',
        uploadedId: 'uploaded-remote',
        supportFileType: 'image',
        progress: 100,
        name: 'remote.png',
        url: 'https://example.com/remote.png',
        size: 456,
      }

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'file payload', files: [localFile as FileEntity, remoteFile as FileEntity] },
          {},
        )
      })

      const payload = vi.mocked(ssePost).mock.calls[0]![1] as {
        body: {
          files: Array<{
            transfer_method: string
            url: string
          }>
        }
      }
      const localPayload = payload.body.files.find((item) => item.transfer_method === 'local_file')
      const remotePayload = payload.body.files.find((item) => item.transfer_method === 'remote_url')

      expect(localPayload).toBeDefined()
      expect(remotePayload).toBeDefined()
      expect(localPayload!.url).toBe('')
      expect(remotePayload!.url).toBe('https://example.com/remote.png')
    })

    it('should abort previous workflow event stream when sending a new message', async () => {
      const callbacksList: HookCallbacks[] = []
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacksList.push(options as HookCallbacks)
      })

      const previousWorkflowAbort = createAbortControllerMock()
      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'first request' }, {})
      })
      act(() => {
        callbacksList[0]!.getAbortController(previousWorkflowAbort)
      })
      await act(async () => {
        await callbacksList[0]!.onCompleted(true)
      })

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'second request' }, {})
      })

      expect(previousWorkflowAbort.abort).toHaveBeenCalledTimes(1)
    })

    it('should skip history patch when completed message is not found', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [{ id: 'other-message', answer: 'unused' }],
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'history mismatch' },
          { onGetConversationMessages },
        )
      })

      await act(async () => {
        callbacks.onData('streamed content', true, {
          messageId: 'm-history',
          conversationId: 'c-history',
          taskId: 't-history',
        })
        await callbacks.onCompleted()
      })

      expect(onGetConversationMessages).toHaveBeenCalled()
      expect(result.current.chatList[result.current.chatList.length - 1]!.content).toBe(
        'streamed content',
      )
    })

    it('should clear suggested questions when suggestion fetch fails after completion', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const config = {
        suggested_questions_after_answer: { enabled: true },
      }
      const onGetSuggestedQuestions = vi.fn().mockRejectedValue(new Error('network'))
      const { result } = renderHookWithConsoleQuery(() => useChat(config as ChatConfig))

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'suggestion failure' },
          { onGetSuggestedQuestions },
        )
      })

      await act(async () => {
        callbacks.onData('answer', true, {
          messageId: 'm-suggest',
          conversationId: 'c-suggest',
          taskId: 't-suggest',
        })
        await callbacks.onCompleted()
      })

      expect(onGetSuggestedQuestions).toHaveBeenCalled()
      expect(result.current.suggestedQuestions).toEqual([])
    })

    it('keeps Loop children out of the public workflow summary during the initial stream', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      const { container, events } = createMultiRoundTrace('loop')

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'loop summary' },
          { isPublicAPI: true },
        )
      })

      act(() => {
        callbacks.onWorkflowStarted({
          workflow_run_id: 'wr-loop',
          task_id: 't-loop',
          message_id: 'm-loop',
        })
        callbacks.onLoopStart({ data: container })
        events.forEach(({ type, data }) => {
          const payload = { data: { ...data, execution_metadata: null } }
          if (type === 'started') callbacks.onNodeStarted(payload)
          else callbacks.onNodeFinished(payload)
        })
        callbacks.onLoopFinish({ data: container })
        const topLevelNode = { node_id: 'answer', id: 'answer-execution' }
        callbacks.onNodeStarted({ data: topLevelNode })
        callbacks.onNodeFinished({ data: { ...topLevelNode, status: 'succeeded' } })
      })

      const latestResponse = result.current.chatList[result.current.chatList.length - 1]
      expect(latestResponse!.workflowProcess?.tracing).toEqual([
        expect.objectContaining({ id: container.id, status: 'succeeded' }),
        expect.objectContaining({ id: 'answer-execution', status: 'succeeded' }),
      ])
    })
  })

  describe('handleResume', () => {
    it('merges parallel tool results into their thoughts when resuming directly', async () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-1',
              content: '',
              isAnswer: true,
              workflow_run_id: 'wr-1',
              agent_thoughts: [],
              siblingIndex: 0,
            },
          ],
        },
      ]
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
      })

      const toolThought = (id: string, tool: string, position: number, observation: string) => ({
        id,
        message_id: 'm-1',
        conversation_id: 'c-1',
        position,
        thought: '',
        tool,
        tool_input: '{}',
        observation,
        message_files: [],
      })

      act(() => {
        callbacks.onThought(toolThought('th-a', 'tool_a', 1, ''))
        callbacks.onThought(toolThought('th-b', 'tool_b', 2, ''))
        callbacks.onThought(toolThought('th-a', 'tool_a', 1, 'result a'))
        callbacks.onThought(toolThought('th-b', 'tool_b', 2, 'result b'))
      })

      const thoughts = result.current.chatList[1]!.agent_thoughts!
      expect(thoughts).toHaveLength(2)
      expect(thoughts.map(({ id, observation }) => [id, observation])).toEqual([
        ['th-a', 'result a'],
        ['th-b', 'result b'],
      ])
    })

    it('should call sseGet to resume a node and handle complex tracing', async () => {
      let callbacks: HookCallbacks
      const onNotifyError = vi.fn()
      const pauseReasons = [{ TYPE: 'external_wait', node_id: 'n-1', wait_id: 'invocation-1' }]

      vi.mocked(sseGet).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-1',
              content: 'initial',
              isAnswer: true,
              agent_thoughts: [
                {
                  id: 'th-1',
                  tool: '',
                  tool_input: '',
                  message_id: 'm-1',
                  conversation_id: 'c-1',
                  observation: '',
                  position: 1,
                  thought: 'thinking',
                  message_files: [],
                },
              ],
              message_files: [],
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true, onNotifyError })
      })

      expect(sseGet).toHaveBeenCalledWith(
        '/workflow/wr-1/events?include_state_snapshot=true&continue_on_pause=true',
        expect.any(Object),
        expect.objectContaining({ onNotifyError }),
      )

      act(() => {
        callbacks.onData(' resumed', true, {
          messageId: 'm-1',
          conversationId: 'c-1',
          taskId: 't-1',
        })

        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', title: 'Node 1' } })

        callbacks.onFile({ id: 'f-1', url: 'test.jpg', type: 'image' })

        callbacks.onThought({
          id: 'th-1',
          message_id: 'm-1',
          thought: 'thinking updated',
          message_files: [],
        })
        callbacks.onThought({
          id: 'th-2',
          message_id: 'm-1',
          thought: 'second thought',
          message_files: [],
        })

        callbacks.onLoopStart({ data: { node_id: 'loop-1' } })
        callbacks.onLoopFinish({ data: { node_id: 'loop-1', status: 'succeeded' } })

        callbacks.onIterationStart({ data: { node_id: 'iter-1' } })
        callbacks.onIterationFinish({ data: { node_id: 'iter-1', status: 'succeeded' } })

        callbacks.onNodeFinished({ data: { node_id: 'n-1', id: 'n-1', status: 'succeeded' } })

        // human input
        callbacks.onHumanInputRequired({ data: { form_id: 'form-h-1', node_id: 'h-1' } })
        callbacks.onHumanInputRequired({
          data: { form_id: 'form-h-1', node_id: 'h-1', updated: true },
        })
        callbacks.onHumanInputFormTimeout({
          data: { form_id: 'form-h-1', node_id: 'h-1', expiration_time: 123 },
        })
        callbacks.onHumanInputFormFilled({ data: { form_id: 'form-h-1', node_id: 'h-1' } })

        callbacks.onTTSChunk('m-1', 'audio1')
        callbacks.onTTSEnd('m-1', 'audio1')

        callbacks.onMessageEnd({
          id: 'm-1',
          metadata: { annotation_reply: { id: 'anno-3', account: { name: 'sys' } } },
        })
        callbacks.onMessageReplace({ answer: 'replaced resume' })

        callbacks.onWorkflowPaused({
          data: { workflow_run_id: 'wr-1', reasons: [{ TYPE: 'human_input', node_id: 'h-1' }] },
        })
        callbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1', reasons: pauseReasons } })

        callbacks.onError()

        // Remove the callbacks.onWorkflowFinished({ data: { status: 'succeeded' } }) call to leave it paused

        callbacks.onCompleted()
      })

      const lastResponse = result.current.chatList[result.current.chatList.length - 1]
      expect(lastResponse!.agent_thoughts![0]!.thought).toBe('thinking updated')

      expect(lastResponse!.workflowProcess?.tracing?.length).toBeGreaterThan(0)
      expect(lastResponse!.workflowProcess?.status).toBe('paused')
      expect(lastResponse!.workflowProcess?.pauseReasons).toEqual(pauseReasons)
      expect(lastResponse!.humanInputFilledFormDataList).toHaveLength(1)
      expect(lastResponse!.humanInputFormDataList).toHaveLength(0)
      expect(lastResponse!.content).toBe('replaced resume')
      expect(sseGet).toHaveBeenCalledTimes(1)

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
      })
      expect(result.current.chatList.at(-1)?.workflowProcess?.pauseReasons).toBeUndefined()

      act(() => {
        callbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1', reasons: pauseReasons } })
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
      })
      expect(result.current.chatList.at(-1)?.workflowProcess?.pauseReasons).toBeUndefined()
    })

    it('should fold workflow agent tool logs into the resumed answer', async () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-1',
              content: '',
              isAnswer: true,
              workflow_run_id: 'wr-1',
              siblingIndex: 0,
            },
          ],
        },
      ]
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
      })

      const agentLog = {
        task_id: 't-1',
        event: 'agent_log',
        data: {
          id: 'run-1:call-1',
          node_id: 'agent-node',
          node_execution_id: 'exec-1',
          parent_id: null,
          label: 'web_search',
          error: null,
          status: 'started',
          data: {
            tool_call_id: 'call-1',
            tool_name: 'web_search',
            tool_input: '{"q":"dify"}',
            tool_output: '',
            node_title: 'Agent',
          },
          metadata: { agent_node_version: '2', kind: 'tool' },
          children: [],
        },
      }

      act(() => {
        callbacks.onAgentLog(agentLog)
      })

      const answer = result.current.chatList.at(-1)!
      expect(answer.workflowAgentActivities).toHaveLength(1)
      expect(answer.workflowAgentActivities![0]!.status).toBe('started')
      expect(answer.workflowAgentActivities![0]!.data.tool_name).toBe('web_search')
    })

    it('should ignore agent logs from a superseded resume subscription', async () => {
      const callbacksList: HookCallbacks[] = []
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacksList.push(options as HookCallbacks)
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-1',
              content: '',
              isAnswer: true,
              workflow_run_id: 'wr-1',
              siblingIndex: 0,
            },
          ],
        },
      ]
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
        result.current.handleResume('m-1', 'wr-2', { isPublicAPI: true })
      })

      const staleLog = {
        task_id: 't-1',
        event: 'agent_log',
        data: {
          id: 'run-1:call-1',
          node_id: 'agent-node',
          node_execution_id: 'exec-1',
          parent_id: null,
          label: 'web_search',
          error: null,
          status: 'started',
          data: {
            tool_call_id: 'call-1',
            tool_name: 'web_search',
            tool_input: '{}',
            tool_output: '',
            node_title: 'Agent',
          },
          metadata: { agent_node_version: '2', kind: 'tool' },
          children: [],
        },
      }

      act(() => {
        callbacksList[0]!.onAgentLog(staleLog)
      })

      const resumedAnswer = result.current.chatList.find((item) => item.id === 'm-1')!
      expect(resumedAnswer.workflowAgentActivities).toBeUndefined()

      act(() => {
        callbacksList[1]!.onAgentLog(staleLog)
      })

      const updatedAnswer = result.current.chatList.find((item) => item.id === 'm-1')!
      expect(updatedAnswer.workflowAgentActivities).toHaveLength(1)
    })

    it('should wait for the resumed event stream before allowing a restored form submission', async () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = createPausedChatTree()
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      let isReady: boolean | undefined
      const readyPromise = result.current
        .prepareHumanInputSubmission()
        .then((ready) => (isReady = ready))

      await act(async () => Promise.resolve())
      expect(isReady).toBeUndefined()

      act(() => {
        result.current.handleSwitchSibling('m-1', { isPublicAPI: true })
      })
      expect(sseGet).toHaveBeenCalledWith(
        '/workflow/wr-1/events?include_state_snapshot=true&continue_on_pause=true',
        expect.any(Object),
        expect.any(Object),
      )

      act(() => {
        callbacks.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })
      await act(async () => readyPromise)

      expect(isReady).toBe(true)
      expect(sseGet).toHaveBeenCalledTimes(1)
    })

    it('should reconnect an idle paused event stream before the next submission', async () => {
      const callbacksList: HookCallbacks[] = []
      const onConversationComplete = vi.fn()
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacksList.push(options as HookCallbacks)
      })

      const prevChatTree = createPausedChatTree()
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', {
          isPublicAPI: true,
          onConversationComplete,
        })
        callbacksList[0]!.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })
      await act(async () => {
        await callbacksList[0]!.onCompleted()
      })
      expect(onConversationComplete).not.toHaveBeenCalled()

      let isReady: boolean | undefined
      const readyPromise = result.current
        .prepareHumanInputSubmission()
        .then((ready) => (isReady = ready))
      expect(sseGet).toHaveBeenCalledTimes(2)
      await act(async () => Promise.resolve())
      expect(isReady).toBeUndefined()

      act(() => {
        callbacksList[1]!.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })
      await act(async () => readyPromise)

      expect(isReady).toBe(true)
      expect(onConversationComplete).not.toHaveBeenCalled()
    })

    it('should reconnect immediately if the event stream idles after submission resumes the run', async () => {
      const callbacksList: HookCallbacks[] = []
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacksList.push(options as HookCallbacks)
      })

      const prevChatTree = createPausedChatTree()
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
        callbacksList[0]!.onWorkflowPaused({ data: { workflow_run_id: 'wr-1' } })
      })
      await act(async () => {
        await result.current.prepareHumanInputSubmission()
        await callbacksList[0]!.onCompleted()
      })

      expect(sseGet).toHaveBeenCalledTimes(2)
      expect(sseGet).toHaveBeenLastCalledWith(
        '/workflow/wr-1/events?include_state_snapshot=true&continue_on_pause=true',
        expect.any(Object),
        expect.any(Object),
      )
    })

    it('should handle non-agent mode resume', async () => {
      let callbacks: HookCallbacks

      vi.mocked(sseGet).mockImplementation(async (url, params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-2',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-2', 'wr-1', { isPublicAPI: true })
      })

      act(() => {
        callbacks.onData(' append', true, { messageId: 'm-2' })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.content).toBe('initial append')
    })

    it('should stop resume completion flow early when hasError is true', async () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const onConversationComplete = vi.fn()
      const onGetSuggestedQuestions = vi.fn()
      const config = { suggested_questions_after_answer: { enabled: true } }
      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-resume-error',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(config as ChatConfig, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-resume-error', 'wr-error', {
          isPublicAPI: true,
          onConversationComplete,
          onGetSuggestedQuestions,
        })
      })
      await act(async () => {
        await callbacks.onCompleted(true)
      })

      expect(onConversationComplete).not.toHaveBeenCalled()
      expect(onGetSuggestedQuestions).not.toHaveBeenCalled()
      expect(result.current.isResponding).toBe(false)
    })

    it('should settle a resume once when the event stream errors', () => {
      let callbacks: HookCallbacks
      const onSendSettled = vi.fn()
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-resume-error',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-resume-error', 'wr-error', {
          isPublicAPI: true,
          onSendSettled,
        })
      })

      act(() => {
        callbacks.onError()
        callbacks.onCompleted(true)
      })

      expect(onSendSettled).toHaveBeenCalledTimes(1)
      expect(onSendSettled).toHaveBeenCalledWith(true)
      expect(result.current.isResponding).toBe(false)
    })

    it('should abort previous workflow event stream when resuming again', () => {
      const callbacksList: HookCallbacks[] = []
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacksList.push(options as HookCallbacks)
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-resume',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )
      const previousWorkflowAbort = createAbortControllerMock()

      act(() => {
        result.current.handleResume('m-resume', 'wr-1', { isPublicAPI: true })
      })
      act(() => {
        callbacksList[0]!.getAbortController(previousWorkflowAbort)
      })
      act(() => {
        result.current.handleResume('m-resume', 'wr-2', { isPublicAPI: true })
      })

      expect(previousWorkflowAbort.abort).toHaveBeenCalledTimes(1)
    })

    it('should clear suggested questions when resume suggestion fetch fails', async () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const config = {
        suggested_questions_after_answer: { enabled: true },
      }
      const onGetSuggestedQuestions = vi
        .fn()
        .mockRejectedValue(new Error('resume suggestion failed'))
      const onConversationComplete = vi.fn()
      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-suggest-resume',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(config as ChatConfig, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-suggest-resume', 'wr-1', {
          isPublicAPI: true,
          onGetSuggestedQuestions,
          onConversationComplete,
        })
      })

      await act(async () => {
        callbacks.onData(' resumed', true, {
          messageId: 'm-suggest-resume',
          conversationId: 'c-resume',
          taskId: 't-resume',
        })
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
        await callbacks.onCompleted()
      })

      expect(onConversationComplete).toHaveBeenCalledWith('c-resume', 'wr-1')
      expect(onGetSuggestedQuestions).toHaveBeenCalled()
      expect(result.current.suggestedQuestions).toEqual([])
    })

    it('should append human input entries and mark tracing node as paused on resume', () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-human-resume',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-human-resume', 'wr-1', { isPublicAPI: true })
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        callbacks.onNodeStarted({ data: { node_id: 'node-1', id: 'node-1' } })
        callbacks.onHumanInputRequired({ data: { form_id: 'form-node-1', node_id: 'node-1' } })
        callbacks.onHumanInputRequired({ data: { form_id: 'form-node-2', node_id: 'node-2' } })
        callbacks.onHumanInputFormFilled({ data: { form_id: 'form-node-1', node_id: 'node-1' } })
        callbacks.onHumanInputFormFilled({ data: { form_id: 'form-node-3', node_id: 'node-3' } })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.humanInputFormDataList?.map((item) => item.node_id)).toEqual(['node-2'])
      expect(lastResponse!.humanInputFilledFormDataList?.map((item) => item.node_id)).toEqual([
        'node-1',
        'node-3',
      ])
      expect(
        lastResponse!.workflowProcess?.tracing?.find((item) => item.node_id === 'node-1')?.status,
      ).toBe('paused')
    })

    it('should handle resume non-annotation lifecycle branches and parallel node finish', () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-resume-branches',
              content: 'initial',
              isAnswer: true,
              siblingIndex: 0,
              workflowProcess: { status: 'running' },
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      act(() => {
        result.current.handleResume('m-resume-branches', 'wr-branches', { isPublicAPI: true })
      })
      act(() => {
        callbacks.onFile({ id: 'f-before-thought', type: 'image', url: 'img.png' })
        callbacks.onThought({
          id: 'th-1',
          message_id: 'm-resume-branches',
          conversation_id: 'c-resume-branches',
          thought: 'thinking',
        })
        callbacks.onMessageEnd({ metadata: { retriever_resources: [{ id: 'r-1' }] }, files: [] })

        callbacks.onLoopStart({ data: { node_id: 'loop-init' } })
        callbacks.onIterationStart({ data: { node_id: 'iter-init' } })
        callbacks.onNodeStarted({
          data: { node_id: 'n-iter', id: 'n-iter', iteration_id: 'iter-skip' },
        })
        callbacks.onNodeFinished({ data: { id: 'n-iter', iteration_id: 'iter-skip' } })
        const { events } = createMultiRoundTrace('loop')
        events.forEach(({ type, data }) => {
          const payload = { data: { ...data, loop_id: 'loop-init', execution_metadata: null } }
          if (type === 'started') callbacks.onNodeStarted(payload)
          else callbacks.onNodeFinished(payload)
        })

        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1' } })
        callbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', title: 'updated' } })
        callbacks.onNodeStarted({
          data: {
            node_id: 'n-parallel',
            id: 'n-parallel',
            execution_metadata: { parallel_id: 'p-1' },
          },
        })
        callbacks.onNodeFinished({
          data: {
            node_id: 'n-parallel',
            id: 'n-parallel',
            execution_metadata: { parallel_id: 'p-1' },
          },
        })

        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-branches', task_id: 't-branches' })
        callbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.message_files).toHaveLength(1)
      expect(lastResponse!.conversationId).toBe('c-resume-branches')
      expect(lastResponse!.citation).toEqual([{ id: 'r-1' }])
      expect(lastResponse!.workflowProcess?.status).toBe('succeeded')
      expect(lastResponse!.workflowProcess?.tracing.map((item) => item.node_id)).toEqual([
        'loop-init',
        'iter-init',
        'n-1',
        'n-parallel',
      ])
    })
  })

  describe('streamed speech', () => {
    it.each([
      [
        'send',
        '/installed/app-1',
        { appId: 'app-1' },
        '/installed-apps/app-1/text-to-audio',
        false,
      ],
      [
        'resume',
        '/installed/app-1',
        { appId: 'app-1' },
        '/installed-apps/app-1/text-to-audio',
        false,
      ],
      ['send', '/chat/tok-1', { token: 'tok-1' }, '/text-to-audio', true],
      ['resume', '/chat/tok-1', { token: 'tok-1' }, '/text-to-audio', true],
      ['send', '/apps/app-1', { appId: 'app-1' }, '/apps/app-1/text-to-audio', false],
      ['resume', '/apps/app-1', { appId: 'app-1' }, '/apps/app-1/text-to-audio', false],
    ])(
      '%s plays speech from %s with the correct API scope',
      (mode, pathname, params: Record<string, string>, url, isPublic) => {
        testNavigation.navigate(pathname, { params })
        const tree = [
          {
            id: 'q',
            content: 'Question',
            isAnswer: false,
            children: [{ id: 'm-tts', content: 'Answer', isAnswer: true, siblingIndex: 0 }],
          },
        ]
        const { result } = renderHookWithConsoleQuery(() => useChat(undefined, undefined, tree))
        act(() => {
          if (mode === 'send')
            result.current.handleSend(streams.sender('url'), { query: 'speech' }, {})
          else result.current.handleResume('m-tts', 'wr-tts', { isPublicAPI: true })
        })
        const callbacks = (mode === 'send' ? vi.mocked(ssePost) : vi.mocked(sseGet)).mock
          .calls[0]![2] as HookCallbacks
        act(() => callbacks.onTTSChunk('m-tts', ''))
        expect(audio.getAudioPlayer).not.toHaveBeenCalled()
        act(() => {
          callbacks.onTTSChunk('m-tts', 'audio-chunk', 'audio/mpeg')
          callbacks.onTTSEnd('m-tts', 'audio-end')
        })
        expect(audio.getAudioPlayer).toHaveBeenCalledExactlyOnceWith(
          url,
          isPublic,
          expect.any(String),
          'none',
          'none',
          expect.any(Function),
        )
        expect(audio.playAudioWithAudio.mock.calls).toEqual([
          ['audio-chunk', true, 'audio/mpeg'],
          ['audio-end', false],
        ])
        expect(audio.resetMsgId).toHaveBeenCalledExactlyOnceWith('m-tts')
      },
    )
  })

  describe('handleStop and handleRestart', () => {
    const activeCall = {
      call_id: 'child',
      target_id: 'target',
      target_kind: 'dify',
      created_at: '2026-12-10T00:00:00Z',
      status: 'running',
      status_details: { lifecycle_status: 'running' },
      reply_state: 'pending',
    } as const

    function startAgentCall(onGetConversationMessages?: () => Promise<unknown>) {
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(
          undefined,
          undefined,
          undefined,
          vi.fn().mockResolvedValue(undefined),
          undefined,
          undefined,
          undefined,
          {
            isNewAgent: true,
          },
        ),
      )
      act(() => {
        void result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'Delegate' },
          { onGetConversationMessages },
        )
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      act(() => {
        callbacks.onData('Partial answer', true, {
          event: 'agent_message',
          messageId: 'answer',
          conversationId: 'conversation',
        })
        callbacks.onAgentCall({
          task_id: 'task',
          conversation_id: 'conversation',
          message_id: 'answer',
          data: {
            ...activeCall,
            messages: [
              {
                sequence: 1,
                role: 'subagent',
                type: 'progress',
                payload: 'First update',
                created_at: activeCall.created_at,
              },
            ],
          },
        })
      })
      return result
    }

    it('retains the streamed answer and exchanges while waiting for the recorded child outcome', async () => {
      vi.useFakeTimers()
      try {
        const stopped = {
          ...activeCall,
          status: 'stopped',
          status_details: { lifecycle_status: 'stopped' },
          status_message: 'Stopped because the parent run ended.',
          reply_state: 'no_reply',
          messages: [
            {
              sequence: 2,
              role: 'subagent',
              type: 'progress',
              payload: 'Last update',
              created_at: activeCall.created_at,
            },
          ],
        }
        const failed = {
          ...activeCall,
          call_id: 'other',
          status: 'failed',
          status_details: { lifecycle_status: 'failed' },
          status_message: 'The Agent execution failed.',
          reply_state: 'no_reply',
        }
        const history = vi
          .fn()
          .mockResolvedValueOnce({ data: [{ id: 'answer', agent_calls: [activeCall, failed] }] })
          .mockResolvedValue({ data: [{ id: 'answer', answer: '', agent_calls: [stopped] }] })
        const result = startAgentCall(history)
        let stop: Promise<unknown>
        await act(async () => {
          stop = result.current.handleStop()
        })
        expect(result.current.chatList.at(-1)?.agent_calls).toMatchObject([
          { status: 'stop_unconfirmed', status_details: { lifecycle_status: 'running' } },
          failed,
        ])
        await act(async () => {
          await vi.advanceTimersByTimeAsync(500)
          await stop!
        })
        expect(result.current.chatList.at(-1)).toMatchObject({
          isError: false,
          agent_response_parts: [
            { type: 'message', content: 'Partial answer' },
            { type: 'agent_call', callId: 'child' },
            { type: 'agent_call', callId: 'other' },
          ],
          agent_calls: [
            {
              status: 'stopped',
              status_message: stopped.status_message,
              messages: [{ payload: 'First update' }, { payload: 'Last update' }],
            },
            failed,
          ],
        })
      } finally {
        vi.useRealTimers()
      }
    })

    it.each(['missing', 'failed'])(
      'leaves an active call unconfirmed when history is %s',
      async (state) => {
        const result = startAgentCall(
          state === 'failed' ? vi.fn().mockRejectedValue(new Error('offline')) : undefined,
        )
        await act(async () => {
          await result.current.handleStop()
        })
        expect(result.current.chatList.at(-1)?.agent_calls?.[0]).toMatchObject({
          status: 'stop_unconfirmed',
          status_details: { lifecycle_status: 'running' },
          messages: [{ payload: 'First update' }],
        })
      },
    )

    it('reloads authoritative Agent activity after stopping the live SSE consumer', async () => {
      const stopChat = vi.fn().mockResolvedValue(undefined)
      const toolActivity = {
        id: 'run:call',
        run_id: 'run',
        tool_call_id: 'call',
        tool_name: 'search',
        status: 'cancelled',
        call_limit: {
          tool_identity: 'operation',
          limit: 3,
          used: 1,
          execution_status: 'unconfirmed',
        },
      }
      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [
          {
            id: 'answer',
            answer: '',
            agent_thoughts: [
              {
                id: 'thought',
                tool: 'search',
                tool_input: '{}',
                observation: '',
                thought: '',
                message_id: 'answer',
                conversation_id: 'conversation',
                position: 1,
                tool_activity: toolActivity,
              },
            ],
          },
        ],
      })
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, stopChat, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )
      act(() => {
        result.current.handleSend(
          streams.sender('chat-messages'),
          { query: 'test' },
          { onGetConversationMessages },
        )
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      const controller = createAbortControllerMock()
      act(() => {
        callbacks.onData('', true, { messageId: 'answer', conversationId: 'conversation' })
        callbacks.onWorkflowStarted({ task_id: 'task' })
        callbacks.getAbortController(controller)
      })
      await act(async () => {
        await result.current.handleStop()
      })
      await act(async () => {
        await callbacks.onCompleted(true)
      })
      expect(stopChat).toHaveBeenCalledWith('task')
      expect(controller.abort).toHaveBeenCalledOnce()
      expect(result.current.chatList.at(-1)?.agent_thoughts?.[0]?.tool_activity).toEqual(
        toolActivity,
      )
    })

    it('waits for stopped Agent history to contain terminal tool activity', async () => {
      vi.useFakeTimers()
      try {
        const activity = {
          id: 'run:call',
          run_id: 'run',
          tool_call_id: 'call',
          tool_name: 'search',
          status: 'running',
        }
        const thought = {
          id: 'thought',
          message_id: 'answer',
          conversation_id: 'conversation',
          tool: 'search',
          tool_input: '{}',
          thought: '',
          observation: '',
          tool_activity: activity,
        }
        const cancelled = {
          ...activity,
          status: 'cancelled',
          call_limit: {
            tool_identity: 'operation',
            limit: 3,
            used: 1,
            execution_status: 'unconfirmed',
          },
        }
        const history = vi
          .fn()
          .mockResolvedValueOnce({ data: [] })
          .mockResolvedValueOnce({ data: [{ id: 'answer', agent_thoughts: [thought] }] })
          .mockResolvedValue({
            data: [{ id: 'answer', agent_thoughts: [{ ...thought, tool_activity: cancelled }] }],
          })
        const complete = vi.fn()
        const { result } = renderHookWithConsoleQuery(() =>
          useChat(
            undefined,
            undefined,
            undefined,
            vi.fn().mockResolvedValue(undefined),
            undefined,
            undefined,
            undefined,
            { isNewAgent: true },
          ),
        )
        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'test' },
            { onGetConversationMessages: history, onConversationComplete: complete },
          )
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        act(() => {
          callbacks.onData('', true, { messageId: 'answer', conversationId: 'conversation' })
          callbacks.onThought(thought)
          callbacks.onWorkflowStarted({ task_id: 'task' })
        })
        let stopped: Promise<unknown>
        await act(async () => {
          stopped = result.current.handleStop()
        })
        expect(history).toHaveBeenCalledTimes(1)
        expect(complete).not.toHaveBeenCalled()
        await act(async () => {
          await vi.advanceTimersByTimeAsync(1000)
          await stopped!
          await callbacks.onCompleted(true)
        })
        expect(history).toHaveBeenCalledTimes(3)
        expect(complete).toHaveBeenCalledOnce()
        expect(result.current.chatList.at(-1)?.agent_thoughts?.[0]?.tool_activity).toEqual(
          cancelled,
        )
      } finally {
        vi.useRealTimers()
      }
    })

    it('does not refresh stopped history after a new send supersedes it', async () => {
      vi.useFakeTimers()
      try {
        const history = vi.fn().mockResolvedValue({ data: [] })
        const complete = vi.fn()
        const { result } = renderHookWithConsoleQuery(() =>
          useChat(
            undefined,
            undefined,
            undefined,
            vi.fn().mockResolvedValue(undefined),
            undefined,
            undefined,
            undefined,
            { isNewAgent: true },
          ),
        )
        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'old' },
            { onGetConversationMessages: history, onConversationComplete: complete },
          )
        })
        const oldCallbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        act(() => {
          oldCallbacks.onData('', true, {
            messageId: 'old-answer',
            conversationId: 'old-conversation',
          })
          oldCallbacks.onWorkflowStarted({ task_id: 'old-task' })
        })
        let stopped: Promise<unknown>
        await act(async () => {
          stopped = result.current.handleStop()
        })
        act(() => {
          vi.setSystemTime(Date.now() + 100)
          result.current.handleSend(streams.sender('chat-messages'), { query: 'new' }, {})
        })
        const newCallbacks = vi.mocked(ssePost).mock.calls[1]![2] as HookCallbacks
        await act(async () => {
          newCallbacks.onData('New answer', true, {
            messageId: 'new-answer',
            conversationId: 'new-conversation',
          })
          await vi.advanceTimersByTimeAsync(500)
          await stopped!
        })
        expect(history).toHaveBeenCalledOnce()
        expect(complete).not.toHaveBeenCalled()
        expect(result.current.chatList.at(-1)?.content).toBe('New answer')
      } finally {
        vi.useRealTimers()
      }
    })

    it('bounds stopped history refresh when the backend does not settle', async () => {
      vi.useFakeTimers()
      try {
        const history = vi.fn().mockResolvedValue({ data: [] })
        const settled = vi.fn()
        const { result } = renderHookWithConsoleQuery(() =>
          useChat(
            undefined,
            undefined,
            undefined,
            vi.fn().mockResolvedValue(undefined),
            undefined,
            undefined,
            undefined,
            { isNewAgent: true },
          ),
        )
        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'test' },
            { onGetConversationMessages: history, onSendSettled: settled },
          )
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        act(() => {
          callbacks.onData('', true, { messageId: 'answer', conversationId: 'conversation' })
          callbacks.onWorkflowStarted({ task_id: 'task' })
        })
        let stopped: Promise<unknown>
        await act(async () => {
          stopped = result.current.handleStop()
        })
        await act(async () => {
          await vi.advanceTimersByTimeAsync(10000)
          await stopped!
        })
        expect(history).toHaveBeenCalledTimes(20)
        expect(settled).toHaveBeenCalledOnce()
        expect(result.current.isResponding).toBe(false)
      } finally {
        vi.useRealTimers()
      }
    })

    it.each(['rejection', 'throw'] as const)(
      'should finish stopping locally and report the failed stop after a service %s',
      async (failure) => {
        const error = new Error('Stop request failed')
        const stopChat = vi.fn(() => {
          if (failure === 'throw') throw error
          return Promise.reject(error)
        })
        const { result, unmount } = renderHookWithConsoleQuery(() =>
          useChat(undefined, undefined, undefined, stopChat),
        )
        act(() => {
          result.current.handleSend(streams.sender('chat-messages'), { query: 'test' }, {})
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        const controller = createAbortControllerMock()
        await act(async () => {
          callbacks.onWorkflowStarted({ task_id: 'task-123' })
          callbacks.getAbortController(controller)
          result.current.handleStop()
        })

        expect(result.current.isResponding).toBe(false)
        expect(controller.abort).toHaveBeenCalledOnce()
        // The response stops locally, and the failed stop request is still reported.
        expect(toast.error).toHaveBeenCalledExactlyOnceWith('requestErrors.generic.unknown')
        unmount()
      },
    )

    it.each([false, true])(
      'should consume a rejected stop request when unmounted is %s',
      async (shouldUnmount) => {
        window.history.replaceState({}, '', '/agent/stop-test')
        const scope = captureAppAccessScope()
        const error = new Response(null, { status: 403 })
        const stopRequest = createDeferred<void>()
        const stopChat = vi.fn(() => stopRequest.promise)
        const { result, unmount } = renderHookWithConsoleQuery(() =>
          useChat(undefined, undefined, undefined, stopChat),
        )

        act(() => {
          result.current.handleSend(
            streams.sender('chat-messages'),
            { query: 'test' },
            { isPublicAPI: true },
          )
        })
        const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
        const controller = createAbortControllerMock()
        act(() => {
          callbacks.onWorkflowStarted({ task_id: 'task-123' })
          callbacks.getAbortController(controller)
          result.current.handleStop()
        })

        expect(stopChat).toHaveBeenCalledWith('task-123')
        expect(result.current.isResponding).toBe(false)
        expect(controller.abort).toHaveBeenCalledOnce()

        await act(async () => {
          if (shouldUnmount) unmount()
          handleAppAccessError(403, { code: 'ip_access_denied' }, scope, error)
          stopRequest.reject(error)
        })
        expect(toast.error).not.toHaveBeenCalled()
      },
    )

    it.each([
      [
        'the translated reason',
        createHttpError(new Response(null, { status: 404 }), {
          code: 'conversation_not_found',
          message: 'Server says why',
        }),
        'appDebug.operation.stopResponding: requestErrors.code.conversation_not_found',
      ],
      [
        'the localized fallback',
        new Error('Stop request failed'),
        'appDebug.operation.stopResponding: common.api.actionFailed',
      ],
    ])('should report %s when a new agent cannot stop', async (_case, error, message) => {
      const stopChat = vi.fn(() => Promise.reject(error))
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, stopChat, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )
      act(() => {
        result.current.handleSend(streams.sender('chat-messages'), { query: 'test' }, {})
      })
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onWorkflowStarted({ task_id: 'task-123' })
        await result.current.handleStop()
      })

      expect(stopChat).toHaveBeenCalledWith('task-123')
      expect(toast.error).toHaveBeenCalledExactlyOnceWith(message)
      expect(result.current.isResponding).toBe(true)
    })

    it('clears messages and suggested questions when restarting', async () => {
      const cb = vi.fn()
      const { result } = renderHookWithConsoleQuery(() =>
        useChat({ suggested_questions_after_answer: { enabled: true } } as ChatConfig),
      )

      await act(async () =>
        result.current.handleSend(
          streams.sender('url'),
          { query: 'Earlier question' },
          {
            onGetSuggestedQuestions: vi.fn().mockResolvedValue({ data: ['Follow up'] }),
          },
        ),
      )
      const callbacks = vi.mocked(ssePost).mock.calls[0]![2] as HookCallbacks
      await act(async () => {
        callbacks.onData('Earlier answer', true, { messageId: 'm-1', conversationId: 'c-1' })
        await callbacks.onCompleted()
      })
      expect(result.current.chatList).toHaveLength(2)
      expect(result.current.suggestedQuestions).toEqual(['Follow up'])
      act(() => result.current.handleRestart(cb))

      expect(cb).toHaveBeenCalled()
      expect(result.current.chatList).toEqual([])
      expect(result.current.suggestedQuestions).toEqual([])
    })

    it('should abort all tracked controllers when stop is triggered', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const stopChat = vi.fn()
      const workflowAbort = createAbortControllerMock()
      const conversationAbort = createAbortControllerMock()
      const suggestedAbort = createAbortControllerMock()
      const config = { suggested_questions_after_answer: { enabled: true } }
      const onGetConversationMessages = vi
        .fn()
        .mockImplementation(
          async (
            _conversationId: string,
            setAbortController: (abortController: AbortController) => void,
          ) => {
            setAbortController(conversationAbort)
            return {
              data: [
                {
                  id: 'm-stop',
                  answer: 'done',
                  message: [{ role: 'assistant', text: 'done' }],
                  created_at: Date.parse('2024-01-01T10:00:00Z') / 1000,
                  answer_tokens: 3,
                  message_tokens: 2,
                  provider_response_latency: 1,
                  inputs: {},
                  query: 'q',
                },
              ],
            }
          },
        )
      const onGetSuggestedQuestions = vi
        .fn()
        .mockImplementation(
          async (
            _messageId: string,
            setAbortController: (abortController: AbortController) => void,
          ) => {
            setAbortController(suggestedAbort)
            return { data: ['s1'] }
          },
        )

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(config as ChatConfig, undefined, undefined, stopChat),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('url'),
          { query: 'stop with aborts' },
          { onGetConversationMessages, onGetSuggestedQuestions },
        )
      })
      act(() => {
        callbacks.getAbortController(workflowAbort)
      })
      await act(async () => {
        callbacks.onData('part', true, {
          messageId: 'm-stop',
          conversationId: 'c-stop',
          taskId: 'task-stop',
        })
        await callbacks.onCompleted()
      })
      act(() => {
        result.current.handleStop()
      })

      expect(stopChat).toHaveBeenCalledWith('task-stop')
      expect(workflowAbort.abort).toHaveBeenCalledTimes(1)
      expect(conversationAbort.abort).toHaveBeenCalledTimes(1)
      expect(suggestedAbort.abort).toHaveBeenCalledTimes(1)
    })

    it('should mark an unmounted continuation stream as an intentional abort', () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })
      const workflowAbort = createAbortControllerMock()
      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [{ id: 'm-1', content: '', isAnswer: true, siblingIndex: 0 }],
        },
      ]
      const { result, unmount } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
        callbacks.getAbortController(workflowAbort)
      })
      unmount()

      expect(workflowAbort.abort).toHaveBeenCalledWith(
        expect.objectContaining({
          name: 'AbortError',
          message: 'The user aborted a request.',
        }),
      )
    })

    it('should keep the first send after a reset acknowledgement', () => {
      let clearChatList = true
      const clearChatListCallback = vi.fn((nextClearChatList: boolean) => {
        clearChatList = nextClearChatList
      })
      const { rerender, result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, undefined, clearChatList, clearChatListCallback),
      )

      expect(clearChatListCallback).toHaveBeenCalledWith(false)

      rerender()

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'first after reset' }, {})
      })

      expect(ssePost).toHaveBeenCalledWith(
        'test-url',
        expect.objectContaining({
          body: expect.objectContaining({
            query: 'first after reset',
          }),
        }),
        expect.any(Object),
      )
      expect(result.current.chatList).toEqual(
        expect.arrayContaining([
          expect.objectContaining({
            content: 'first after reset',
            isAnswer: false,
          }),
        ]),
      )
    })
  })

  describe('annotations and siblings', () => {
    const prevChatTree = [
      {
        id: 'q-1',
        content: 'query',
        isAnswer: false,
        children: [
          {
            id: 'a-1',
            content: 'answer 1',
            isAnswer: true,
            workflow_run_id: 'wr-1',
            humanInputFormDataList: [{ form_id: 'form-n-1', node_id: 'n-1' }],
            siblingIndex: 0,
            annotation: { id: 'anno-old', authorName: 'user' },
          },
        ],
      },
    ]

    it('should handle annotation events', () => {
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      // Edited
      act(() => {
        result.current.handleAnnotationEdited('edited query', 'edited answer', 1)
      })
      expect(result.current.chatList[0]!.content).toBe('edited query')
      expect(result.current.chatList[1]!.content).toBe('edited answer')

      // Added
      act(() => {
        result.current.handleAnnotationAdded('anno-1', 'admin', 'q2', 'a2', 1)
      })
      expect(result.current.chatList[1]!.annotation?.id).toBe('anno-1')
      expect(result.current.chatList[1]!.annotation?.authorName).toBe('admin')

      // Removed
      act(() => {
        result.current.handleAnnotationRemoved(1)
      })
      expect(result.current.chatList[1]!.annotation?.id).toBe('')
    })

    it('should handle switch sibling and trigger handleResume if human input', () => {
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree as ChatItemInTree[]),
      )

      act(() => {
        result.current.handleSwitchSibling('a-1', { isPublicAPI: true })
      })

      // Should automatically call handleResume -> sseGet for human input
      expect(sseGet).toHaveBeenCalledWith(
        '/workflow/wr-1/events?include_state_snapshot=true&continue_on_pause=true',
        expect.any(Object),
        expect.any(Object),
      )
    })

    it('should walk nested siblings without resuming when no pending human input exists', () => {
      const nestedTree = [
        {
          id: 'q-root',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'a-root',
              content: 'answer',
              isAnswer: true,
              siblingIndex: 0,
              children: [
                {
                  id: 'q-deep',
                  content: 'deep question',
                  isAnswer: false,
                  children: [
                    {
                      id: 'a-deep',
                      content: 'deep answer',
                      isAnswer: true,
                      siblingIndex: 0,
                    },
                  ],
                },
              ],
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() => useChat(undefined, undefined, nestedTree))
      act(() => {
        result.current.handleSwitchSibling('a-deep', { isPublicAPI: true })
      })
      expect(result.current.chatList.map((item) => item.id)).toEqual([
        'q-root',
        'a-root',
        'q-deep',
        'a-deep',
      ])
      expect(sseGet).not.toHaveBeenCalled()
    })
  })

  describe('streamed messages and restored history', () => {
    it('should handle onFile fallbacks for audio, video, bin types', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(streams.sender('url'), { query: 'file types' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({
          workflow_run_id: 'wr-1',
          task_id: 't-1',
          message_id: 'm-files',
        })

        // No transferMethod, type: video
        callbacks.onFile({ id: 'f-vid', type: 'video', url: 'vid.mp4' })
        // No transferMethod, type: audio
        callbacks.onFile({ id: 'f-aud', type: 'audio', url: 'aud.mp3' })
        // No transferMethod, type: bin
        callbacks.onFile({ id: 'f-bin', type: 'bin', url: 'file.bin' })
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.message_files).toHaveLength(3)
      expect(lastResponse!.message_files![0]!.type).toBe('video/mp4')
      expect(lastResponse!.message_files![0]!.supportFileType).toBe('video')
      expect(lastResponse!.message_files![1]!.type).toBe('audio/mpeg')
      expect(lastResponse!.message_files![1]!.supportFileType).toBe('audio')
      expect(lastResponse!.message_files![2]!.type).toBe('application/octet-stream')
      expect(lastResponse!.message_files![2]!.supportFileType).toBe('document')
    })

    it('should handle onMessageEnd empty citation and empty processed files fallbacks', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(streams.sender('url'), { query: 'citations' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({
          workflow_run_id: 'wr-1',
          task_id: 't-1',
          message_id: 'm-cite',
        })
        callbacks.onMessageEnd({ id: 'm-cite', metadata: {} }) // No retriever_resources or annotation_reply
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.citation).toEqual([])
    })

    it.each(['send', 'resume'] as const)(
      'should deduplicate message_end files on %s without degrading metadata and sync agent_response_parts',
      async (stream) => {
        let callbacks: HookCallbacks
        if (stream === 'send') {
          vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
            callbacks = options as HookCallbacks
          })
        } else {
          vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
            callbacks = options as HookCallbacks
          })
        }

        const prevChatTree =
          stream === 'resume'
            ? ([
                {
                  id: 'q-resume',
                  content: 'query',
                  isAnswer: false,
                  children: [
                    {
                      id: 'm-pdf',
                      content: 'initial',
                      isAnswer: true,
                      message_files: [],
                      siblingIndex: 0,
                    },
                  ],
                },
              ] as ChatItemInTree[])
            : undefined

        const { result } = renderHookWithConsoleQuery(() =>
          useChat(undefined, undefined, prevChatTree, undefined, undefined, undefined, undefined, {
            isNewAgent: true,
          }),
        )

        await act(async () => {
          if (stream === 'send')
            await result.current.handleSend(streams.sender('url'), { query: 'generate pdf' }, {})
          else await result.current.handleResume('m-pdf', 'wr-resume', { isPublicAPI: true })
        })

        act(() => {
          callbacks.onFile({
            id: 'f-msg-legacy',
            type: 'document',
            url: '/files/tools/tool-legacy.pdf?sign=live',
          })
          callbacks.onFile({
            id: 'f-msg-keep-url',
            type: 'document',
            url: '/files/tools/tool-keep.pdf?sign=live',
            filename: 'keep.pdf',
            mime_type: 'application/pdf',
            size: 768,
            transfer_method: 'tool_file',
            upload_file_id: 'tool-keep',
          })
          callbacks.onThought({
            id: 'thought-1',
            message_id: 'm-pdf',
            position: 1,
            thought: '',
            observation: 'created',
            tool: 'pdf_tool',
            tool_input: '{}',
            message_files: ['f-thought-pdf', 'f-thought-legacy'],
          })
          callbacks.onFile({
            id: 'f-thought-pdf',
            type: 'document',
            url: '/files/tools/tool-1.pdf?sign=live',
            filename: 'report.pdf',
            mime_type: 'application/pdf',
            size: 4096,
            transfer_method: 'tool_file',
            upload_file_id: 'tool-1',
          })
          callbacks.onFile({
            id: 'f-thought-legacy',
            type: 'document',
            url: '/files/tools/tool-2.pdf?sign=live',
          })
          callbacks.onMessageEnd({
            id: 'm-pdf',
            metadata: {},
            files: [
              {
                related_id: 'f-thought-pdf',
                filename: 'tool-1.pdf',
                mime_type: 'application/octet-stream',
                size: 0,
                extension: '.pdf',
                type: 'document',
                transfer_method: 'tool_file',
                url: '/files/tools/tool-1.pdf?sign=end',
                upload_file_id: 'tool-1',
              },
              {
                related_id: 'f-thought-legacy',
                filename: 'backfilled.pdf',
                mime_type: 'application/pdf',
                size: 1536,
                extension: '.pdf',
                type: 'document',
                transfer_method: 'tool_file',
                url: '/files/tools/tool-2.pdf?sign=end',
                upload_file_id: 'tool-2',
              },
              {
                related_id: 'f-msg-legacy',
                filename: 'summary.pdf',
                mime_type: 'application/pdf',
                size: 1024,
                extension: '.pdf',
                type: 'document',
                transfer_method: 'tool_file',
                url: '/files/tools/tool-legacy.pdf?sign=end',
                upload_file_id: 'tool-legacy',
              },
              {
                related_id: 'f-msg-keep-url',
                filename: 'keep.pdf',
                mime_type: 'application/pdf',
                size: 768,
                extension: '.pdf',
                type: 'document',
                transfer_method: 'tool_file',
                url: '',
                upload_file_id: 'tool-keep',
              },
              {
                related_id: 'f-end-only',
                filename: 'extra.pdf',
                mime_type: 'application/pdf',
                size: 512,
                extension: '.pdf',
                type: 'document',
                transfer_method: 'tool_file',
                url: '/files/tools/tool-extra.pdf?sign=end',
                upload_file_id: 'tool-extra',
              },
            ],
          })
        })

        const responseItem = result.current.chatList.at(-1)!
        expect(responseItem.allFiles?.map((file) => file.id)).toEqual(['f-end-only'])

        const thoughtFiles = responseItem.agent_thoughts?.[0]?.message_files ?? []
        expect(thoughtFiles.map((file) => file.id)).toEqual(['f-thought-pdf', 'f-thought-legacy'])
        expect(thoughtFiles[0]!.name).toBe('report.pdf')
        expect(thoughtFiles[0]!.type).toBe('application/pdf')
        expect(thoughtFiles[0]!.size).toBe(4096)
        expect(thoughtFiles[0]!.url).toBe('/files/tools/tool-1.pdf?sign=end')
        expect(getFilePreviewKind(thoughtFiles[0]!)).toBe('pdf')

        expect(thoughtFiles[1]!.name).toBe('backfilled.pdf')
        expect(thoughtFiles[1]!.type).toBe('application/pdf')
        expect(thoughtFiles[1]!.size).toBe(1536)
        expect(thoughtFiles[1]!.url).toBe('/files/tools/tool-2.pdf?sign=end')
        expect(thoughtFiles[1]!.uploadedId).toBe('tool-2')
        expect(getFilePreviewKind(thoughtFiles[1]!)).toBe('pdf')

        const messageFile = responseItem.message_files?.[0]
        expect(messageFile?.id).toBe('f-msg-legacy')
        expect(messageFile?.name).toBe('summary.pdf')
        expect(messageFile?.type).toBe('application/pdf')
        expect(messageFile?.size).toBe(1024)
        expect(messageFile?.url).toBe('/files/tools/tool-legacy.pdf?sign=end')
        expect(messageFile?.uploadedId).toBe('tool-legacy')
        expect(getFilePreviewKind(messageFile!)).toBe('pdf')

        const keptUrlFile = responseItem.message_files?.[1]
        expect(keptUrlFile?.id).toBe('f-msg-keep-url')
        expect(keptUrlFile?.url).toBe('/files/tools/tool-keep.pdf?sign=live')
        expect(getFilePreviewKind(keptUrlFile!)).toBe('pdf')

        const thoughtPart = responseItem.agent_response_parts?.find(
          (part) => part.type === 'thought' && part.thought.id === 'thought-1',
        )
        expect(thoughtPart?.type).toBe('thought')
        const thoughtPartFiles =
          thoughtPart?.type === 'thought' ? thoughtPart.thought.message_files : undefined
        expect(thoughtPartFiles?.map((file) => file.name)).toEqual(['report.pdf', 'backfilled.pdf'])
        expect(thoughtPartFiles?.map((file) => file.type)).toEqual([
          'application/pdf',
          'application/pdf',
        ])
        expect(thoughtPartFiles?.map((file) => file.url)).toEqual([
          '/files/tools/tool-1.pdf?sign=end',
          '/files/tools/tool-2.pdf?sign=end',
        ])
      },
    )

    it.each(['onIterationStart', 'onNodeStarted', 'onLoopStart'] as const)(
      'restores tracing from %s when saved history has no trace array',
      async (event) => {
        const tree = [
          {
            id: 'q',
            content: 'Question',
            isAnswer: false,
            children: [
              {
                id: 'm',
                content: 'Answer',
                isAnswer: true,
                siblingIndex: 0,
                workflowProcess: { status: WorkflowRunningStatus.Running },
              },
            ],
          },
        ]
        const { result } = renderHookWithConsoleQuery(() =>
          useChat(undefined, undefined, tree as ChatItemInTree[]),
        )
        await act(async () => result.current.handleResume('m', 'wr', { isPublicAPI: true }))
        const callbacks = vi.mocked(sseGet).mock.calls[0]![2] as HookCallbacks
        act(() =>
          callbacks[event]({ data: { id: 'trace-1', node_id: 'node-1', title: 'Restored node' } }),
        )
        expect(result.current.chatList[1]!.workflowProcess?.tracing).toEqual([
          expect.objectContaining({
            id: 'trace-1',
            node_id: 'node-1',
            title: 'Restored node',
            status: WorkflowRunningStatus.Running,
          }),
        ])
      },
    )

    it('should handle onCompleted fallback to answer when agent thought does not match and provider latency is 0', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [
          {
            id: 'm-completed',
            answer: 'final answer',
            message: [{ role: 'user', text: 'hi' }],
            agent_thoughts: [{ thought: 'thinking different from answer' }],
            created_at: Date.parse('2024-01-01T10:00:00Z') / 1000,
            answer_tokens: 10,
            message_tokens: 5,
            provider_response_latency: 0,
            inputs: {},
            query: 'hi',
          },
        ],
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'fetch test latency zero' },
          {
            onGetConversationMessages,
          },
        )
      })

      await act(async () => {
        callbacks.onData(' data', true, { messageId: 'm-completed', conversationId: 'c-latency' })
        await callbacks.onCompleted()
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.content).toBe('final answer')
      expect(lastResponse!.more?.latency).toBe('0.00')
      expect(lastResponse!.more?.tokens_per_second).toBeUndefined()
    })

    it('should handle completed conversation history when message log is missing', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [
          {
            id: 'm-without-log',
            answer: 'final answer',
            agent_thoughts: [],
            created_at: Date.parse('2024-01-01T10:00:00Z') / 1000,
            inputs: {},
            query: 'hi',
          },
        ],
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'fetch test missing log' },
          {
            onGetConversationMessages,
          },
        )
      })

      await act(async () => {
        callbacks.onData(' data', true, {
          messageId: 'm-without-log',
          conversationId: 'c-without-log',
        })
        await callbacks.onCompleted()
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.content).toBe('final answer')
      expect(lastResponse!.log).toEqual([
        {
          role: 'assistant',
          text: 'final answer',
          files: [],
        },
      ])
      expect(lastResponse!.more?.tokens).toBe(0)
      expect(lastResponse!.more?.latency).toBe('0.00')
      expect(lastResponse!.more?.tokens_per_second).toBeUndefined()
    })

    it('should replace new agent streaming response parts with completed conversation history', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [
          {
            id: 'm-new-agent-history',
            answer: 'history top-level answer',
            message: [{ role: 'user', text: 'hi' }],
            agent_thoughts: [
              {
                id: 'history-thought',
                thought: 'history thought',
                answer: 'history agent answer',
                files: ['history-file', 'deleted-file'],
                tool: '',
                tool_input: '',
                observation: '',
                position: 1,
              },
            ],
            message_files: [
              {
                id: 'history-file',
                belongs_to: 'assistant',
                filename: 'report.pdf',
                mime_type: 'application/pdf',
                size: 42,
                transfer_method: 'tool_file',
                upload_file_id: 'tool-file',
                type: 'document',
                url: 'https://files.test/report.pdf?sign=report',
              },
            ],
            retriever_resources: [{ id: 'history-citation', content: 'history citation' }],
            metadata: { reasoning: { history: 'history reasoning' } },
            created_at: Date.parse('2024-01-01T10:00:00Z') / 1000,
            answer_tokens: 10,
            message_tokens: 5,
            provider_response_latency: 0.5,
            workflow_run_id: 'history-workflow-run',
            feedback: { rating: 'like' },
            inputs: {},
            query: 'hi',
          },
        ],
      })

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, undefined, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )

      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'new agent history' },
          {
            onGetConversationMessages,
          },
        )
      })

      await act(async () => {
        callbacks.onWorkflowStarted({
          workflow_run_id: 'stream-workflow-run',
          task_id: 'stream-task',
        })
        callbacks.onThought({ id: 'stream-thought', thought: 'stream thought' })
        callbacks.onData(' stream answer', true, {
          event: 'agent_message',
          messageId: 'm-new-agent-history',
          conversationId: 'c-new-agent-history',
        })
        callbacks.onReasoning({
          data: {
            message_id: 'm-new-agent-history',
            node_id: 'stream',
            reasoning: 'stream reasoning',
          },
        })
        callbacks.onMessageEnd({
          id: 'm-new-agent-history',
          metadata: {
            retriever_resources: [{ id: 'stream-citation', content: 'stream citation' }],
          },
          files: [{ id: 'stream-file', type: 'image', url: 'stream.png' }],
        })
        await callbacks.onCompleted()
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.content).toBe('history top-level answer')
      expect(lastResponse!.agent_response_parts).toBeUndefined()
      expect(lastResponse!.workflow_run_id).toBe('history-workflow-run')
      expect(lastResponse!.workflowProcess).toBeUndefined()
      expect(lastResponse!.citation).toEqual([
        { id: 'history-citation', content: 'history citation' },
      ])
      expect(lastResponse!.reasoningContent).toEqual({ history: 'history reasoning' })
      expect(lastResponse!.message_files).toEqual([expect.objectContaining({ id: 'history-file' })])
      expect(lastResponse!.allFiles).toBeUndefined()
      expect(lastResponse!.feedback).toEqual({ rating: 'like' })
      expect(lastResponse!.agent_thoughts).toEqual([
        expect.objectContaining({
          id: 'history-thought',
          thought: 'history thought',
          answer: 'history agent answer',
          message_files: [
            expect.objectContaining({
              id: 'history-file',
              name: 'report.pdf',
              supportFileType: 'document',
              transferMethod: 'tool_file',
              type: 'application/pdf',
              size: 42,
              url: 'https://files.test/report.pdf?sign=report',
              uploadedId: 'tool-file',
            }),
          ],
        }),
      ])
    })

    it('should handle onCompleted using agent thought when thought matches answer', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [
          {
            id: 'm-matched',
            answer: 'matched thought',
            message: [{ role: 'user', text: 'hi' }],
            agent_thoughts: [{ thought: 'matched thought' }],
            created_at: Date.parse('2024-01-01T10:00:00Z') / 1000,
            answer_tokens: 10,
            message_tokens: 5,
            provider_response_latency: 0.5,
            inputs: {},
            query: 'hi',
          },
        ],
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(
          streams.sender('test-url'),
          { query: 'fetch test match thought' },
          {
            onGetConversationMessages,
          },
        )
      })

      await act(async () => {
        callbacks.onData(' data', true, { messageId: 'm-matched', conversationId: 'c-matched' })
        await callbacks.onCompleted()
      })

      const lastResponse = result.current.chatList[1]
      expect(lastResponse!.content).toBe('') // isUseAgentThought sets content to empty string
    })

    it('should append message chunks to agent thought by default after agent thoughts', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())
      act(() => {
        result.current.handleSend(streams.sender('url'), { query: 'agent onThought' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })

        // onThought when array is implicitly empty
        callbacks.onThought({ id: 'th-1', thought: 'initial thought' })

        // onData comes from message/agent_message events and should render as answer content.
        callbacks.onData(' appended', false, { messageId: 'm-thought' })
      })

      const lastResponse = result.current.chatList[result.current.chatList.length - 1]
      expect(lastResponse!.content).toBe('')
      expect(lastResponse!.agent_thoughts).toHaveLength(1)
      expect(lastResponse!.agent_thoughts![0]!.thought).toBe('initial thought appended')
    })

    it('retains a child call and merges its exchange updates when replacing streamed parts with history', async () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })
      const onGetConversationMessages = vi.fn().mockResolvedValue({
        data: [{ id: 'm-1', answer: 'Canonical answer', agent_thoughts: [] }],
      })
      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, undefined, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )
      await act(async () => {
        await result.current.handleSend(
          streams.sender('url'),
          { query: 'Delegate research' },
          {
            onGetConversationMessages,
          },
        )
      })

      const createdAt = '2026-12-10T00:00:00Z'
      const firstMessage = {
        sequence: 1,
        role: 'subagent',
        type: 'progress',
        payload: 'Research started',
        created_at: createdAt,
      } as const
      const secondMessage = { ...firstMessage, sequence: 2, payload: 'Research completed' }
      const event = {
        task_id: 't-1',
        conversation_id: 'c-1',
        message_id: 'm-1',
        data: {
          call_id: 'call-1',
          target_id: 'agent-2',
          target_kind: 'dify',
          created_at: createdAt,
          status: 'running',
          status_details: { lifecycle_status: 'running' },
          reply_state: 'pending',
        },
      } as const
      act(() => {
        callbacks.onAgentCall({ ...event, data: { ...event.data, messages: [firstMessage] } })
        callbacks.onData(' answer', true, { event: 'agent_message', messageId: 'm-1' })
        callbacks.onAgentCall({
          ...event,
          data: { ...event.data, messages: [firstMessage, secondMessage], next_sequence: 2 },
        })
        callbacks.onAgentCall({
          ...event,
          data: {
            ...event.data,
            messages: [],
            status: 'succeeded',
            status_details: { lifecycle_status: 'succeeded' },
            reply_state: 'received',
            output: 'Research result',
          },
        })
      })

      expect(result.current.chatList.at(-1)?.agent_response_parts).toEqual([
        { type: 'agent_call', callId: 'call-1' },
        { type: 'message', content: ' answer' },
      ])
      await act(async () => callbacks.onCompleted())

      expect(onGetConversationMessages).toHaveBeenCalledWith('c-1', expect.any(Function))
      expect(result.current.chatList.at(-1)).toMatchObject({
        id: 'm-1',
        content: 'Canonical answer',
        agent_calls: [
          {
            status: 'succeeded',
            messages: [firstMessage, secondMessage],
            output: 'Research result',
          },
        ],
      })
    })

    it('should preserve response part order for new agent when agent thoughts and messages interleave', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, undefined, undefined, undefined, undefined, undefined, {
          isNewAgent: true,
        }),
      )
      act(() => {
        result.current.handleSend(streams.sender('url'), { query: 'agent onThought' }, {})
      })

      act(() => {
        callbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
        callbacks.onThought({ id: 'th-1', thought: 'initial thought' })
        callbacks.onData(' first answer', false, { event: 'agent_message', messageId: 'm-thought' })
        callbacks.onData(' continued answer', false, { event: 'message', messageId: 'm-thought' })
        callbacks.onThought({ id: 'th-2', thought: 'second thought' })
        callbacks.onData(' second answer', false, {
          event: 'agent_message',
          messageId: 'm-thought',
        })
      })

      const lastResponse = result.current.chatList[result.current.chatList.length - 1]
      expect(lastResponse!.content).toBe('')
      expect(lastResponse!.agent_thoughts).toHaveLength(2)
      expect(lastResponse!.agent_thoughts![0]!.thought).toBe('initial thought')
      expect(lastResponse!.agent_response_parts).toEqual([
        {
          type: 'thought',
          thought: expect.objectContaining({ id: 'th-1', thought: 'initial thought' }),
        },
        { type: 'message', content: ' first answer continued answer' },
        {
          type: 'thought',
          thought: expect.objectContaining({ id: 'th-2', thought: 'second thought' }),
        },
        { type: 'message', content: ' second answer' },
      ])
    })
  })

  it('removes the annotation on a nested answer without changing its ancestors', () => {
    vi.mocked(sseGet).mockImplementation(async (_url, _params, _options) => {})

    const nestedTree = [
      {
        id: 'q-root',
        content: 'query',
        isAnswer: false,
        children: [
          {
            id: 'a-root',
            content: 'answer root',
            isAnswer: true,
            siblingIndex: 0,
            children: [
              {
                id: 'q-deep',
                content: 'deep question',
                isAnswer: false,
                children: [
                  {
                    id: 'a-deep',
                    content: 'deep answer to find',
                    annotation: { id: 'deep-annotation', authorName: 'Editor' },
                    isAnswer: true,
                    siblingIndex: 0,
                  },
                ],
              },
            ],
          },
        ],
      },
    ]

    // Render the chat with the nested tree
    const { result } = renderHookWithConsoleQuery(() => useChat(undefined, undefined, nestedTree))

    // Setting TargetNodeId triggers state update using produceChatTreeNode internally
    act(() => {
      // AnnotationEdited uses produceChatTreeNode to find target Question/Answer nodes
      result.current.handleAnnotationRemoved(3)
    })

    expect(result.current.chatList.map((item) => item.content)).toEqual([
      'query',
      'answer root',
      'deep question',
      'deep answer to find',
    ])
    expect(result.current.chatList[3]!.annotation?.id).toBe('')
  })

  it('should cover baseFile with transferMethod and without file type in handleResume and handleSend', () => {
    let resumeCallbacks: HookCallbacks
    vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
      resumeCallbacks = options as HookCallbacks
    })
    let sendCallbacks: HookCallbacks
    vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
      sendCallbacks = options as HookCallbacks
    })

    const { result } = renderHookWithConsoleQuery(() => useChat())

    act(() => {
      result.current.handleSend(streams.sender('url'), { query: 'test base file' }, {})
    })

    const prevChatTree = [
      {
        id: 'q-resume',
        content: 'query',
        isAnswer: false,
        children: [
          {
            id: 'm-resume',
            content: 'initial',
            isAnswer: true,
            siblingIndex: 0,
          },
        ],
      },
    ]
    const { result: resumeResult } = renderHookWithConsoleQuery(() =>
      useChat(undefined, undefined, prevChatTree),
    )
    act(() => {
      resumeResult.current.handleResume('m-resume', 'wr-1', { isPublicAPI: true })
    })

    act(() => {
      const fileWithMethodAndNoType = {
        id: 'f-1',
        transferMethod: 'remote_url',
        type: undefined,
        name: 'uploaded.png',
      }
      sendCallbacks.onFile(fileWithMethodAndNoType)
      resumeCallbacks.onFile(fileWithMethodAndNoType)

      // Test the inner condition in handleSend `!isAgentMode` where we also push to current files
      sendCallbacks.onFile({ ...fileWithMethodAndNoType, id: 'f-2' })
    })

    const lastSendResponse = result.current.chatList[1]
    expect(lastSendResponse!.message_files).toHaveLength(2)

    const lastResumeResponse = resumeResult.current.chatList[1]
    expect(lastResumeResponse!.message_files).toHaveLength(1)
  })

  it('should preserve filename, MIME type, size, transfer_method, and PDF preview on live send and resume message_file events', async () => {
    let resumeCallbacks: HookCallbacks
    vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
      resumeCallbacks = options as HookCallbacks
    })
    let sendCallbacks: HookCallbacks
    vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
      sendCallbacks = options as HookCallbacks
    })

    const { result: sendResult } = renderHookWithConsoleQuery(() => useChat())
    await act(async () => {
      await sendResult.current.handleSend(streams.sender('url'), { query: 'export report' }, {})
    })

    const prevChatTree = [
      {
        id: 'q-resume-pdf',
        content: 'export report',
        isAnswer: false,
        children: [
          {
            id: 'm-resume-pdf',
            content: 'working',
            isAnswer: true,
            siblingIndex: 0,
          },
        ],
      },
    ]
    const { result: resumeResult } = renderHookWithConsoleQuery(() =>
      useChat(undefined, undefined, prevChatTree),
    )
    await act(async () => {
      await resumeResult.current.handleResume('m-resume-pdf', 'wr-pdf', { isPublicAPI: true })
    })

    const streamedPdf = {
      id: 'mf-pdf-1',
      type: 'custom',
      belongs_to: 'assistant',
      url: '/files/tools/tool-pdf-1.pdf?timestamp=1&nonce=n&sign=s',
      filename: 'report.pdf',
      mime_type: 'application/pdf',
      size: 4096,
      transfer_method: 'tool_file',
      upload_file_id: 'tool-pdf-1',
    }

    act(() => {
      sendCallbacks.onFile(streamedPdf)
      resumeCallbacks.onFile(streamedPdf)
    })

    const expectedFile = {
      id: 'mf-pdf-1',
      name: 'report.pdf',
      type: 'application/pdf',
      size: 4096,
      progress: 100,
      transferMethod: 'tool_file',
      supportFileType: 'document',
      uploadedId: 'tool-pdf-1',
      url: '/files/tools/tool-pdf-1.pdf?timestamp=1&nonce=n&sign=s',
    }

    const sendFile = sendResult.current.chatList[1]!.message_files![0]!
    expect(sendFile).toEqual(expectedFile)
    expect(getFilePreviewKind(sendFile)).toBe('pdf')

    const resumeFile = resumeResult.current.chatList[1]!.message_files![0]!
    expect(resumeFile).toEqual(expectedFile)
    expect(getFilePreviewKind(resumeFile)).toBe('pdf')
  })

  it('should cover parallel_id tracing matches in iteration and loop finish', () => {
    let sendCallbacks: HookCallbacks
    vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
      sendCallbacks = options as HookCallbacks
    })

    const { result } = renderHookWithConsoleQuery(() => useChat())
    act(() => {
      result.current.handleSend(streams.sender('url'), { query: 'test parallel_id' }, {})
    })

    act(() => {
      sendCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })

      // parallel_id in execution_metadata
      sendCallbacks.onIterationStart({
        data: { node_id: 'iter-1', execution_metadata: { parallel_id: 'pid-1' } },
      })
      sendCallbacks.onIterationFinish({
        data: {
          node_id: 'iter-1',
          execution_metadata: { parallel_id: 'pid-1' },
          status: 'succeeded',
        },
      })

      // no parallel_id
      sendCallbacks.onLoopStart({ data: { node_id: 'loop-1' } })
      sendCallbacks.onLoopFinish({ data: { node_id: 'loop-1', status: 'succeeded' } })

      // parallel_id in root item but finish has it in execution_metadata
      sendCallbacks.onNodeStarted({ data: { node_id: 'n-1', id: 'n-1', parallel_id: 'pid-2' } })
      sendCallbacks.onNodeFinished({
        data: { node_id: 'n-1', id: 'n-1', execution_metadata: { parallel_id: 'pid-2' } },
      })
    })

    const lastResponse = result.current.chatList[1]
    const tracing = lastResponse!.workflowProcess!.tracing
    expect(tracing).toHaveLength(3)
    expect(tracing[0]!.status).toBe('succeeded')
    expect(tracing[1]!.status).toBe('succeeded')
  })

  it('should cover baseFile with ALL fields, avoiding all fallbacks', () => {
    let sendCallbacks: HookCallbacks
    vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
      sendCallbacks = options as HookCallbacks
    })

    const { result } = renderHookWithConsoleQuery(() => useChat())

    act(() => {
      result.current.handleSend(streams.sender('url'), { query: 'test exact file' }, {})
    })

    act(() => {
      sendCallbacks.onWorkflowStarted({ workflow_run_id: 'wr-1', task_id: 't-1' })
      sendCallbacks.onFile({
        id: 'exact-1',
        type: 'custom/mime',
        transferMethod: 'local_file',
        url: 'exact.url',
        supportFileType: 'blob',
        progress: 50,
        name: 'exact.name',
        size: 1024,
      })
    })

    const lastResponse = result.current.chatList[result.current.chatList.length - 1]
    expect(lastResponse!.message_files).toHaveLength(1)
    expect(lastResponse!.message_files![0]!.type).toBe('custom/mime')
    expect(lastResponse!.message_files![0]!.size).toBe(1024)
  })

  it('should cover edge case where node_id is missing or index is -1 in handleResume onNodeFinished and onLoopFinish', () => {
    let resumeCallbacks: HookCallbacks
    vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
      resumeCallbacks = options as HookCallbacks
    })

    const prevChatTree = [
      {
        id: 'q-index',
        content: 'query',
        isAnswer: false,
        children: [
          {
            id: 'm-index',
            content: 'initial',
            isAnswer: true,
            siblingIndex: 0,
            workflowProcess: { status: WorkflowRunningStatus.Running, tracing: [] },
          },
        ],
      },
    ]
    const { result } = renderHookWithConsoleQuery(() => useChat(undefined, undefined, prevChatTree))
    act(() => {
      result.current.handleResume('m-index', 'wr-1', { isPublicAPI: true })
    })

    act(() => {
      // ID doesn't exist in tracing
      resumeCallbacks.onNodeFinished({
        data: { id: 'missing', execution_metadata: { parallel_id: 'missing-pid' } },
      })

      // Node ID doesn't exist in tracing
      resumeCallbacks.onLoopFinish({ data: { node_id: 'missing-loop', status: 'succeeded' } })

      // Parallel ID doesn't match
      resumeCallbacks.onIterationFinish({
        data: {
          node_id: 'missing-iter',
          execution_metadata: { parallel_id: 'missing-pid' },
          status: 'succeeded',
        },
      })
    })

    const lastResponse = result.current.chatList[1]
    expect(lastResponse!.workflowProcess?.tracing).toHaveLength(0) // None were updated
  })

  it('clears previous suggestions when the next resumed run cannot fetch them', async () => {
    let resumeCallbacks: HookCallbacks
    vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
      resumeCallbacks = options as HookCallbacks
    })

    const onGetSuggestedQuestions = vi
      .fn()
      .mockImplementationOnce((_id, getAbort) => {
        if (getAbort) {
          getAbort(new AbortController())
        }
        return Promise.resolve({ data: ['Suggested 1', 'Suggested 2'] })
      })
      .mockImplementationOnce((_id, getAbort) => {
        if (getAbort) {
          getAbort(new AbortController())
        }
        return Promise.reject(new Error('error'))
      })

    const config = {
      suggested_questions_after_answer: { enabled: true },
    }

    const prevChatTree = [
      {
        id: 'q',
        content: 'query',
        isAnswer: false,
        children: [{ id: 'm-1', content: 'initial', isAnswer: true, siblingIndex: 0 }],
      },
    ]

    // Success branch
    const { result } = renderHookWithConsoleQuery(() =>
      useChat(config as ChatConfig, undefined, prevChatTree),
    )
    act(() => {
      result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true, onGetSuggestedQuestions })
    })

    await act(async () => {
      resumeCallbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
      await resumeCallbacks.onCompleted()
    })
    expect(result.current.suggestedQuestions).toEqual(['Suggested 1', 'Suggested 2'])

    act(() => {
      result.current.handleResume('m-1', 'wr-2', { isPublicAPI: true, onGetSuggestedQuestions })
    })
    await act(async () => {
      resumeCallbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
      await resumeCallbacks.onCompleted()
    })
    expect(result.current.suggestedQuestions).toHaveLength(0)
  })

  it('should cover handleAnnotationAdded updating node', async () => {
    const prevChatTree = [
      {
        id: 'q-1',
        content: 'q',
        isAnswer: false,
        children: [{ id: 'a-1', content: 'a', isAnswer: true, siblingIndex: 0 }],
      },
    ]
    const { result } = renderHookWithConsoleQuery(() => useChat(undefined, undefined, prevChatTree))
    await act(async () => {
      // (annotationId, authorName, query, answer, index)
      result.current.handleAnnotationAdded('anno-id', 'author', 'q-new', 'a-new', 1)
    })
    expect(result.current.chatList[0]!.content).toBe('q-new')
    expect(result.current.chatList[1]!.content).toBe('a')
    expect(result.current.chatList[1]!.annotation?.logAnnotation?.content).toBe('a-new')
    expect(result.current.chatList[1]!.annotation?.id).toBe('anno-id')
  })

  describe('reasoning (separated mode)', () => {
    it('accumulates reasoning deltas per node and marks finished on is_final (handleSend)', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'hi' }, {})
      })
      act(() => {
        callbacks.onData('answer', true, { messageId: 'm-1', conversationId: 'c-1', taskId: 't-1' })
      })

      act(() => {
        callbacks.onReasoning({ data: { message_id: 'm-1', reasoning: 'let me ', node_id: 'llm' } })
        callbacks.onReasoning({ data: { message_id: 'm-1', reasoning: 'think', node_id: 'llm' } })
      })

      const responseItem = result.current.chatList[1]!
      expect(responseItem.reasoningContent).toEqual({ llm: 'let me think' })
      expect(responseItem.reasoningFinished).toBeUndefined()
      // answer stays clean — reasoning never leaks into content
      expect(responseItem.content).toBe('answer')

      act(() => {
        callbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: '', node_id: 'llm', is_final: true },
        })
      })
      expect(result.current.chatList[1]!.reasoningContent).toEqual({ llm: 'let me think' })
      expect(result.current.chatList[1]!.reasoningFinished).toBe(true)
    })

    it('keys reasoning by node and falls back to "_" when node_id is absent (handleSend)', () => {
      let callbacks: HookCallbacks
      vi.mocked(ssePost).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const { result } = renderHookWithConsoleQuery(() => useChat())

      act(() => {
        result.current.handleSend(streams.sender('test-url'), { query: 'hi' }, {})
      })
      act(() => {
        callbacks.onData('answer', true, { messageId: 'm-1', conversationId: 'c-1', taskId: 't-1' })
      })

      act(() => {
        callbacks.onReasoning({ data: { message_id: 'm-1', reasoning: 'a', node_id: 'llm-1' } })
        callbacks.onReasoning({ data: { message_id: 'm-1', reasoning: 'b', node_id: 'llm-2' } })
        callbacks.onReasoning({ data: { message_id: 'm-1', reasoning: 'c' } })
      })

      expect(result.current.chatList[1]!.reasoningContent).toEqual({
        'llm-1': 'a',
        'llm-2': 'b',
        _: 'c',
      })
    })

    it('accumulates reasoning onto an existing answer node on resume (handleResume / sseGet)', () => {
      let callbacks: HookCallbacks
      vi.mocked(sseGet).mockImplementation(async (_url, _params, options) => {
        callbacks = options as HookCallbacks
      })

      const prevChatTree = [
        {
          id: 'q-1',
          content: 'query',
          isAnswer: false,
          children: [
            {
              id: 'm-1',
              content: 'initial',
              isAnswer: true,
              message_files: [],
              siblingIndex: 0,
            },
          ],
        },
      ]

      const { result } = renderHookWithConsoleQuery(() =>
        useChat(undefined, undefined, prevChatTree),
      )

      act(() => {
        result.current.handleResume('m-1', 'wr-1', { isPublicAPI: true })
      })

      act(() => {
        callbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'resumed ', node_id: 'llm' },
        })
        callbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'thought', node_id: 'llm', is_final: true },
        })
      })

      const responseItem = result.current.chatList.find((item) => item.id === 'm-1')!
      expect(responseItem.reasoningContent).toEqual({ llm: 'resumed thought' })
      expect(responseItem.reasoningFinished).toBe(true)
    })
  })
})
