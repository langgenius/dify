import type { useWorkflowRun } from '../../../../hooks/use-workflow-run'
import type { WorkflowTranslate } from '@/app/components/workflow/run/utils/format-log/parallel'
import type { Shape as WorkflowStoreShape } from '@/app/components/workflow/store/workflow'
import type { VarInInspect } from '@/types/workflow'
import { useQuery } from '@tanstack/react-query'
import { act, waitFor } from '@testing-library/react'
import { useLayoutEffect } from 'react'
import { createMultiRoundTrace, createNode } from '@/app/components/workflow/__tests__/fixtures'
import {
  baseRunningData,
  renderWorkflowFlowHook as renderHook,
} from '@/app/components/workflow/__tests__/workflow-test-env'
import { useSetWorkflowVarsWithValue as useFetchWorkflowInspectVars } from '@/app/components/workflow/hooks/use-fetch-workflow-inspect-vars'
import formatNodeList from '@/app/components/workflow/run/utils/format-log'
import { getIterationResultList } from '@/app/components/workflow/run/utils/format-log/iteration'
import {
  BlockEnum,
  NodeRunningStatus,
  VarType,
  WorkflowRunningStatus,
} from '@/app/components/workflow/types'
import { consoleQuery } from '@/service/console'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { seedToolProviders } from '@/test/console/tool-providers'
import { createDeferred } from '@/test/deferred'
import { withSelectorKey } from '@/test/i18n-mock'
import { useChat } from '../../hooks'

type HandleRun = ReturnType<typeof useWorkflowRun>['handleRun']
type RunCallbacks = NonNullable<Parameters<HandleRun>[1]>

const { fetchAllInspectVars, fetchLastRun, fetchMessage } = vi.hoisted(() => ({
  fetchAllInspectVars: vi.fn(),
  fetchLastRun: vi.fn(),
  fetchMessage: vi.fn(),
}))
const mockHandleRun = vi.fn<HandleRun>()

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.messages.byMessageId.get': fetchMessage,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get': (...args: unknown[]) =>
        fetchLastRun(...args),
    }),
  }
})

vi.mock('@/service/workflow', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/workflow')>()),
  fetchAllInspectVars: (...args: unknown[]) => fetchAllInspectVars(...args),
}))

// Event fixtures omit unrelated protocol fields while preserving the real callback names.
type EventFixture<T> = T extends object ? { [K in keyof T]?: EventFixture<T[K]> } : T
type SSECallbacks = {
  [K in keyof RunCallbacks]-?: NonNullable<RunCallbacks[K]> extends (...args: infer A) => infer R
    ? (...args: { [I in keyof A]: EventFixture<A[I]> }) => R
    : never
}

const inspectNode = createNode({
  id: 'node-1',
  data: {
    type: BlockEnum.Code,
    title: 'Code',
    outputs: { answer: { type: VarType.string } },
    _runningStatus: NodeRunningStatus.Succeeded,
  },
})

const inspectVar: VarInInspect = {
  id: 'var-1',
  type: 'node',
  name: 'answer',
  description: 'Answer',
  selector: ['node-1', 'answer'],
  value_type: VarType.string,
  value: 'completed',
  edited: false,
  visible: true,
  is_truncated: false,
  full_content: null,
}

type FetchInspectVars = ReturnType<typeof useFetchWorkflowInspectVars>['fetchInspectVars']

function useChatWithRealInspector(
  config: Parameters<typeof useChat>[0],
  registerFetchInspectVars: (fetchInspectVars: FetchInspectVars) => void,
) {
  const { fetchInspectVars } = useFetchWorkflowInspectVars()
  useQuery({
    ...consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get.queryOptions({
      input: { params: { app_id: 'app-1', node_id: 'node-1' } },
    }),
    staleTime: Infinity,
  })
  useLayoutEffect(() => {
    registerFetchInspectVars(fetchInspectVars)
  }, [fetchInspectVars, registerFetchInspectVars])
  return useChat(config)
}

describe('useChat – handleSend SSE callbacks', () => {
  let capturedCallbacks: SSECallbacks

  beforeEach(() => {
    mockHandleRun.mockReset()
    fetchAllInspectVars.mockReset().mockResolvedValue([inspectVar])
    fetchLastRun.mockReset().mockResolvedValue({ id: 'last-run-2', status: 'succeeded' })
    fetchMessage.mockReset()
    mockHandleRun.mockImplementation((_params: unknown, callbacks: unknown) => {
      capturedCallbacks = callbacks as SSECallbacks
    })
  })

  function renderChat(
    config: Parameters<typeof useChat>[0] = {},
    initialStoreState: Partial<WorkflowStoreShape> = {},
  ) {
    let realFetchInspectVars: FetchInspectVars = async () => undefined
    const fetchInspectVars: FetchInspectVars = (params) => realFetchInspectVars(params)
    const registerFetchInspectVars = (nextFetchInspectVars: FetchInspectVars) => {
      realFetchInspectVars = nextFetchInspectVars
    }
    const { queryClient } = createConsoleQueryWrapper()
    seedToolProviders(queryClient, {
      builtInTools: [],
      customTools: [],
      workflowTools: [],
      mcpTools: [],
    })
    queryClient.setQueryData(consoleQuery.spec.schemaDefinitions.get.queryKey(), [])
    const lastRunKey =
      consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.lastRun.get.queryKey({
        input: { params: { app_id: 'app-1', node_id: 'node-1' } },
      })
    queryClient.setQueryData(lastRunKey, { id: 'last-run-1', status: 'succeeded' })

    return {
      ...renderHook(() => useChatWithRealInspector(config, registerFetchInspectVars), {
        resource: { kind: 'app', appId: 'app-1', mode: 'workflow' },
        nodes: [inspectNode],
        queryClient,
        initialStoreState,
        hooksStoreProps: { handleRun: mockHandleRun, fetchInspectVars },
      }),
      lastRunKey,
      queryClient,
    }
  }

  function setupAndSend(
    config: Parameters<typeof useChat>[0] = {},
    initialStoreState: Parameters<typeof renderChat>[1] = {},
  ) {
    const hook = renderChat(config, initialStoreState)
    act(() => {
      hook.result.current.handleSend(
        { query: 'test' },
        {
          onGetSuggestedQuestions: vi.fn().mockResolvedValue({ data: ['q1'] }),
        },
      )
    })
    return hook
  }

  function startWorkflow(overrides: Record<string, unknown> = {}) {
    act(() => {
      capturedCallbacks.onWorkflowStarted({
        workflow_run_id: 'wfr-1',
        task_id: 'task-1',
        conversation_id: undefined,
        message_id: undefined,
        ...overrides,
      })
    })
  }

  function startNode(nodeId: string, traceId: string, extra: Record<string, unknown> = {}) {
    act(() => {
      capturedCallbacks.onNodeStarted({
        data: { node_id: nodeId, id: traceId, ...extra },
      })
    })
  }

  describe('onData', () => {
    it('accumulates chunks and establishes question, answer and conversation IDs', () => {
      const { result } = setupAndSend()
      act(() => {
        capturedCallbacks.onData('Hello', true, {
          conversationId: 'c1',
          messageId: 'm1',
          taskId: 't1',
        })
        capturedCallbacks.onData(' world', false, {
          conversationId: 'other-conversation',
          messageId: 'm1',
          taskId: 't1',
        })
      })
      expect(result.current.conversationId).toBe('c1')
      expect(result.current.chatList).toEqual([
        expect.objectContaining({ id: 'question-m1', content: 'test', isAnswer: false }),
        expect.objectContaining({
          id: 'm1',
          content: 'Hello world',
          isAnswer: true,
          parentMessageId: 'question-m1',
        }),
      ])
    })

    it('adopts a late message ID without losing earlier content', () => {
      const { result } = setupAndSend()
      act(() => {
        capturedCallbacks.onData('first ', true, {
          conversationId: '',
          messageId: '',
          taskId: 't1',
        })
        capturedCallbacks.onData('second', false, {
          conversationId: 'ignored',
          messageId: 'late-id',
          taskId: 't1',
        })
      })
      expect(result.current.conversationId).toBe('')
      expect(result.current.chatList).toHaveLength(2)
      expect(result.current.chatList[1]).toMatchObject({
        id: 'late-id',
        content: 'first second',
        parentMessageId: 'question-late-id',
      })
    })
  })

  describe('onReasoning', () => {
    const findAnswer = (result: { current: ReturnType<typeof useChat> }) =>
      result.current.chatList.find((item) => item.isAnswer && !item.isOpeningStatement)

    it('should accumulate reasoning per node without leaking into content', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'let me ', node_id: 'llm' },
        })
        capturedCallbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'think', node_id: 'llm' },
        })
      })

      const answer = findAnswer(result)
      expect(answer!.reasoningContent).toEqual({ llm: 'let me think' })
      expect(answer!.reasoningFinished).toBeUndefined()
      expect(answer!.content).toBe('')
    })

    it('should key reasoning by node and fall back to "_" when node_id is absent', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'a', node_id: 'llm-1' },
        })
        capturedCallbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'b', node_id: 'llm-2' },
        })
        capturedCallbacks.onReasoning({ data: { message_id: 'm-1', reasoning: 'c' } })
      })

      expect(findAnswer(result)!.reasoningContent).toEqual({ 'llm-1': 'a', 'llm-2': 'b', _: 'c' })
    })

    it('should ignore empty reasoning and mark finished when is_final is set', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: 'done', node_id: 'llm' },
        })
        capturedCallbacks.onReasoning({
          data: { message_id: 'm-1', reasoning: '', node_id: 'llm', is_final: true },
        })
      })

      const answer = findAnswer(result)
      expect(answer!.reasoningContent).toEqual({ llm: 'done' })
      expect(answer!.reasoningFinished).toBe(true)
    })
  })

  describe('onCompleted', () => {
    it('refreshes real inspector state and invalidates cached last-run data when not paused', async () => {
      const { lastRunKey, queryClient, result, store } = setupAndSend()
      expect(result.current.isResponding).toBe(true)
      await act(async () => {
        await capturedCallbacks.onCompleted(false)
      })
      expect(result.current.isResponding).toBe(false)
      await waitFor(() =>
        expect(store.getState().nodesWithInspectVars).toEqual([
          expect.objectContaining({
            nodeId: 'node-1',
            vars: [expect.objectContaining({ id: 'var-1', value: 'completed' })],
          }),
        ]),
      )
      await waitFor(() =>
        expect(queryClient.getQueryData(lastRunKey)).toEqual({
          id: 'last-run-2',
          status: 'succeeded',
        }),
      )
    })

    it('leaves inspector and last-run data unchanged when workflow is paused', async () => {
      const { lastRunKey, queryClient, result, store } = setupAndSend(
        {},
        {
          workflowRunningData: baseRunningData({
            result: { status: WorkflowRunningStatus.Paused },
          }),
        },
      )
      await act(async () => {
        await capturedCallbacks.onCompleted(false)
      })
      expect(store.getState().nodesWithInspectVars).toEqual([])
      expect(queryClient.getQueryData(lastRunKey)).toEqual({
        id: 'last-run-1',
        status: 'succeeded',
      })
      expect(result.current.isResponding).toBe(false)
    })

    it('should set error content on response item when hasError with errorMessage', async () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onData('partial', true, {
          conversationId: 'c1',
          messageId: 'msg-err',
          taskId: 't1',
        })
      })

      await act(async () => {
        await capturedCallbacks.onCompleted(true, 'Something went wrong')
      })

      const answer = result.current.chatList.find((item) => item.id === 'msg-err')
      expect(answer!.content).toBe('Something went wrong')
      expect(answer!.isError).toBe(true)
    })

    it('should not set error content when hasError is true but errorMessage is empty', async () => {
      const { result } = setupAndSend()
      act(() =>
        capturedCallbacks.onData('Partial response', true, {
          messageId: 'partial',
          taskId: 't1',
          conversationId: 'c1',
        }),
      )
      await act(async () => {
        await capturedCallbacks.onCompleted(true)
      })
      expect(result.current.isResponding).toBe(false)
      expect(result.current.chatList[1]).toMatchObject({
        id: 'partial',
        content: 'Partial response',
      })
    })

    it('should fetch suggested questions when enabled and invoke abort controller callback', async () => {
      const cancelSuggested = vi.fn()
      const mockGetSuggested = vi
        .fn()
        .mockImplementation((_id: string, onCancel: (cancel: () => void) => void) => {
          onCancel(cancelSuggested)
          return Promise.resolve({ data: ['suggestion1'] })
        })
      const hook = renderChat({ suggested_questions_after_answer: { enabled: true } })

      mockHandleRun.mockImplementation((_params: unknown, callbacks: unknown) => {
        capturedCallbacks = callbacks as SSECallbacks
      })

      act(() => {
        hook.result.current.handleSend(
          { query: 'test' },
          {
            onGetSuggestedQuestions: mockGetSuggested,
          },
        )
      })

      await act(async () => {
        await capturedCallbacks.onCompleted(false)
      })

      expect(hook.result.current.suggestedQuestions).toEqual(['suggestion1'])
      act(() => hook.result.current.handleStop())
      expect(cancelSuggested).toHaveBeenCalledTimes(1)
    })

    it('should set suggestedQuestions to empty array when fetch fails', async () => {
      const mockGetSuggested = vi.fn().mockRejectedValue(new Error('fail'))
      const hook = renderChat({ suggested_questions_after_answer: { enabled: true } })

      mockHandleRun.mockImplementation((_params: unknown, callbacks: unknown) => {
        capturedCallbacks = callbacks as SSECallbacks
      })

      act(() => {
        hook.result.current.handleSend(
          { query: 'test' },
          {
            onGetSuggestedQuestions: mockGetSuggested,
          },
        )
      })

      await act(async () => {
        await capturedCallbacks.onCompleted(false)
      })

      expect(hook.result.current.suggestedQuestions).toEqual([])
    })
  })

  describe('onError', () => {
    it('should set isResponding to false', () => {
      const { result } = setupAndSend()
      act(() => {
        capturedCallbacks.onError('Stream failed')
      })
      expect(result.current.isResponding).toBe(false)
    })
  })

  describe('onMessageEnd', () => {
    it('should update citation and files', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onData('response', true, {
          conversationId: 'c1',
          messageId: 'msg-1',
          taskId: 't1',
        })
      })

      act(() => {
        capturedCallbacks.onMessageEnd({
          metadata: { retriever_resources: [{ document_id: 'r1' }] },
          files: [],
        })
      })

      const answer = result.current.chatList.find((item) => item.id === 'msg-1')
      expect(answer!.citation).toEqual([{ document_id: 'r1' }])
    })

    it('should default citation to empty array when no retriever_resources', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onData('response', true, {
          conversationId: 'c1',
          messageId: 'msg-1',
          taskId: 't1',
        })
      })

      act(() => {
        capturedCallbacks.onMessageEnd({ metadata: {}, files: [] })
      })

      const answer = result.current.chatList.find((item) => item.id === 'msg-1')
      expect(answer!.citation).toEqual([])
    })
  })

  describe('onMessageReplace', () => {
    it('should replace answer content on responseItem', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onData('old', true, {
          conversationId: 'c1',
          messageId: 'msg-1',
          taskId: 't1',
        })
      })

      act(() => {
        capturedCallbacks.onMessageReplace({ answer: 'replaced' })
      })

      const answer = result.current.chatList.find((item) => item.id === 'msg-1')
      expect(answer!.content).toBe('replaced')
    })
  })

  it('retains a final child call snapshot received after stopping preview', () => {
    const { result } = setupAndSend()
    startWorkflow({ message_id: 'answer-1' })
    startNode('agent', 'execution-1', { node_type: BlockEnum.Agent })
    act(() => {
      result.current.handleStop()
      capturedCallbacks.onAgentLog({
        data: {
          node_execution_id: 'execution-1',
          node_id: 'agent',
          id: 'log-1',
          metadata: { type: 'agent_call' },
          data: {
            call_id: 'call-1',
            target_kind: 'dify',
            target_id: 'agent-1',
            created_at: '2026-12-14T01:00:00Z',
            status: 'stopped',
            status_details: {
              lifecycle_status: 'stopped',
              stop_confirmed_at: '2026-12-14T01:00:04Z',
            },
            status_message: 'Stopped because the parent run ended.',
            reply_state: 'no_reply',
          },
        },
      })
      capturedCallbacks.onWorkflowFinished({ data: { status: 'stopped' } })
    })
    expect(
      result.current.chatList.at(-1)?.workflowProcess?.tracing[0]?.subagentCalls,
    ).toMatchObject([
      {
        call_id: 'call-1',
        status: 'stopped',
        status_message: 'Stopped because the parent run ended.',
      },
    ])
  })

  it('keeps the partial answer and settles preview traces without requiring a child call', async () => {
    const { result } = setupAndSend()
    startWorkflow({ message_id: 'answer-1' })
    startNode('agent', 'execution-1', { node_type: BlockEnum.Agent })
    act(() => {
      capturedCallbacks.onData('Already written', true, { messageId: 'answer-1' })
      result.current.handleStop()
    })
    await act(async () => {
      await capturedCallbacks.onCompleted(true, 'AbortError: signal is aborted without reason')
    })
    expect(result.current.isResponding).toBe(false)
    expect(result.current.chatList.at(-1)?.isError).toBeFalsy()
    expect(result.current.chatList.at(-1)).toMatchObject({
      content: 'Already written',
      workflowProcess: { status: 'stop_unconfirmed', tracing: [{ status: 'stop_unconfirmed' }] },
    })
    act(() => {
      capturedCallbacks.onWorkflowFinished({
        data: { status: 'stopped', error: 'User requested stop' },
      })
    })
    expect(result.current.chatList.at(-1)).toMatchObject({
      content: 'Already written',
      workflowProcess: { status: 'stopped', tracing: [{ id: 'execution-1', status: 'stopped' }] },
    })
  })

  describe('onWorkflowStarted', () => {
    it('should create workflow process with Running status', () => {
      const { result } = setupAndSend()

      act(() => {
        capturedCallbacks.onWorkflowStarted({
          workflow_run_id: 'wfr-1',
          task_id: 'task-1',
          conversation_id: 'conv-1',
          message_id: 'msg-1',
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer).toMatchObject({
        id: 'msg-1',
        workflow_run_id: 'wfr-1',
        parentMessageId: 'question-msg-1',
      })
      expect(result.current.conversationId).toBe('conv-1')
      expect(answer!.workflowProcess!.status).toBe('running')
      expect(answer!.workflowProcess!.tracing).toEqual([])
    })

    it('should not override existing conversationId when conversation_id is null', () => {
      const { result } = setupAndSend()
      startWorkflow()
      expect(result.current.conversationId).toBe('')
    })

    it('should resume existing workflow process when tracing exists', () => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('n1', 'trace-1')
      startWorkflow({ workflow_run_id: 'wfr-2', task_id: 'task-2' })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.status).toBe('running')
      expect(answer!.workflowProcess!.tracing).toEqual([
        expect.objectContaining({ id: 'trace-1', node_id: 'n1', status: 'running' }),
      ])
    })
  })

  describe('onWorkflowFinished', () => {
    it('shows the answer from an external run snapshot that also contains files', () => {
      const { result } = setupAndSend()
      startWorkflow()
      act(() => {
        capturedCallbacks.onExternalWorkflowSnapshot(
          { id: 'wfr-1', status: 'paused', inputs: {}, outputs: {}, graph: {} },
          [
            {
              id: 'external-execution',
              node_id: 'external',
              status: 'paused',
              process_data: { external_invocation_id: 'invocation-1' },
            },
          ],
        )
      })
      expect(result.current.isResponding).toBe(true)
      act(() => {
        capturedCallbacks.onExternalWorkflowSnapshot(
          {
            id: 'wfr-1',
            status: 'succeeded',
            inputs: {},
            outputs: { answer: 'Actual remote answer', files: [] },
            graph: {},
          },
          [
            {
              id: 'external-execution',
              node_id: 'external',
              status: 'succeeded',
              process_data: { external_invocation_id: 'invocation-1' },
            },
          ],
        )
      })
      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer?.workflowProcess?.status).toBe('succeeded')
      expect(answer?.workflowProcess?.tracing[0]?.status).toBe('succeeded')
      expect(answer?.content).toBe('Actual remote answer')
      expect(result.current.isResponding).toBe(false)
    })

    it('preserves streamed moderated text when the snapshot only contains the raw answer', () => {
      const { result } = setupAndSend({
        sensitive_word_avoidance: { enabled: true, config: { outputs_config: { enabled: true } } },
      })
      startWorkflow()
      act(() => {
        capturedCallbacks.onMessageReplace({ answer: 'Moderated reply' })
        capturedCallbacks.onExternalWorkflowSnapshot(
          {
            id: 'wfr-1',
            status: 'succeeded',
            inputs: {},
            outputs: { answer: 'Raw remote answer' },
            graph: {},
          },
          [],
        )
      })

      const answer = result.current.chatList.find((item) => item.isAnswer)
      expect(answer?.content).toBe('Moderated reply')
    })

    it.each(['paused', 'normal'])(
      'waits for the moderated reply when the saved message is %s and empty',
      async (status) => {
        vi.useFakeTimers()
        try {
          fetchMessage
            .mockResolvedValueOnce({ workflow_run_id: 'wfr-1', status, answer: '' })
            .mockResolvedValueOnce({
              workflow_run_id: 'wfr-1',
              status: 'normal',
              answer: 'Moderated reply',
            })
          const { result } = setupAndSend({
            sensitive_word_avoidance: {
              enabled: true,
              config: { outputs_config: { enabled: true } },
            },
          })
          startWorkflow({ message_id: 'message-1' })
          let complete: ReturnType<SSECallbacks['onCompleted']>
          await act(async () => {
            capturedCallbacks.onExternalWorkflowSnapshot(
              { id: 'wfr-1', status: 'paused', inputs: {}, outputs: {}, graph: {} },
              [],
            )
            capturedCallbacks.onExternalWorkflowSnapshot(
              {
                id: 'wfr-1',
                status: 'succeeded',
                inputs: {},
                outputs: { answer: 'Raw remote answer', files: [] },
                graph: {},
              },
              [],
            )
            complete = capturedCallbacks.onCompleted(false)
          })

          expect(result.current.chatList.find((item) => item.isAnswer)?.content).toBe('')
          expect(result.current.isResponding).toBe(true)
          expect(fetchMessage).toHaveBeenCalledWith(
            { params: { app_id: 'app-1', message_id: 'message-1' } },
            { signal: expect.any(AbortSignal) },
          )

          await act(async () => {
            await vi.runOnlyPendingTimersAsync()
            await complete
          })

          expect(result.current.chatList.find((item) => item.isAnswer)?.content).toBe(
            'Moderated reply',
          )
          expect(result.current.isResponding).toBe(false)
          expect(fetchMessage).toHaveBeenCalledTimes(2)
        } finally {
          vi.useRealTimers()
        }
      },
    )

    it('discards a saved reply that arrives after the preview restarts', async () => {
      const savedMessage = createDeferred<{
        workflow_run_id: string
        status: string
        answer: string
      }>()
      fetchMessage.mockReturnValueOnce(savedMessage.promise)
      const { result } = setupAndSend({
        sensitive_word_avoidance: { enabled: true, config: { outputs_config: { enabled: true } } },
      })
      startWorkflow({ message_id: 'message-1' })
      let complete: ReturnType<SSECallbacks['onCompleted']>
      act(() => {
        capturedCallbacks.onExternalWorkflowSnapshot(
          { id: 'wfr-1', status: 'succeeded', outputs: { answer: 'Raw answer', files: [] } },
          [],
        )
        complete = capturedCallbacks.onCompleted(false)
      })
      expect(fetchMessage).toHaveBeenCalledOnce()
      act(() => result.current.handleRestart())

      await act(async () => {
        savedMessage.resolve({
          workflow_run_id: 'wfr-1',
          status: 'normal',
          answer: 'Previous reply',
        })
        await complete
      })

      expect(result.current.chatList).toEqual([])
      expect(result.current.isResponding).toBe(false)
    })

    it('should update workflow process status', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onWorkflowFinished({ data: { status: 'succeeded' } })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.status).toBe('succeeded')
    })

    it('should store workflow finished error on workflow process', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onWorkflowFinished({
          data: { status: 'failed', error: 'Invalid upload file' },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.status).toBe('failed')
      expect(answer!.workflowProcess!.error).toBe('Invalid upload file')
    })
  })

  it.each([
    ['iteration', 'onIterationStart', 'onIterationFinish'],
    ['loop', 'onLoopStart', 'onLoopFinish'],
  ] as const)(
    'updates only the matching %s trace through its lifecycle',
    (_kind, start, finish) => {
      const { result } = setupAndSend()
      startWorkflow()
      act(() => capturedCallbacks[start]({ data: { id: 'trace-1', node_id: 'container' } }))
      const traces = () =>
        result.current.chatList.find((item) => item.isAnswer)!.workflowProcess!.tracing
      expect(traces()).toEqual([
        expect.objectContaining({ id: 'trace-1', node_id: 'container', status: 'running' }),
      ])
      const initial = structuredClone(traces())
      act(() =>
        capturedCallbacks[finish]({
          data: { id: 'unknown', node_id: 'other', status: 'succeeded' },
        }),
      )
      expect(traces()).toEqual(initial)
      act(() =>
        capturedCallbacks[finish]({
          data: {
            id: 'trace-1',
            node_id: 'container',
            status: 'succeeded',
            outputs: { result: 'done' },
          },
        }),
      )
      expect(traces()).toEqual([
        expect.objectContaining({
          id: 'trace-1',
          status: 'succeeded',
          outputs: { result: 'done' },
        }),
      ])
    },
  )

  describe('onNodeStarted / onNodeRetry / onNodeFinished', () => {
    it('replays the same execution without duplicating its trace or losing extras', () => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('node-1', 'trace-1', { extras: { icon: 'saved-icon' } })
      startNode('node-1', 'trace-1', { extras: {} })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.tracing).toHaveLength(1)
      const trace = answer!.workflowProcess!.tracing[0]
      expect(trace!.id).toBe('trace-1')
      expect(trace!.node_id).toBe('node-1')
      expect(trace!.status).toBe('running')
      expect(trace!.extras).toEqual({ icon: 'saved-icon' })
    })

    it('should push retry data to tracing', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onNodeRetry({
          data: { node_id: 'node-1', id: 'retry-1', retry_index: 1 },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.tracing).toHaveLength(1)
      const trace = answer!.workflowProcess!.tracing[0]
      expect(trace!.id).toBe('retry-1')
      expect(trace!.node_id).toBe('node-1')
      expect(trace!.retry_index).toBe(1)
    })

    it('should update tracing entry on finish by id', () => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('node-1', 'trace-1')

      act(() => {
        capturedCallbacks.onNodeFinished({
          data: {
            node_id: 'node-1',
            id: 'trace-1',
            status: 'succeeded',
            outputs: { text: 'done' },
          },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.tracing).toHaveLength(1)
      const trace = answer!.workflowProcess!.tracing[0]
      expect(trace!.id).toBe('trace-1')
      expect(trace!.status).toBe('succeeded')
      expect(trace!.outputs).toEqual({ text: 'done' })
    })

    it('should not update tracing on finish when id does not match', () => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('node-1', 'trace-1')

      act(() => {
        capturedCallbacks.onNodeFinished({
          data: { node_id: 'node-x', id: 'trace-x', status: 'succeeded' },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.tracing).toHaveLength(1)
      const trace = answer!.workflowProcess!.tracing[0]
      expect(trace!.id).toBe('trace-1')
      expect(trace!.status).toBe('running')
    })
  })

  it.each(['iteration', 'parallel iteration', 'loop'] as const)(
    'keeps the input for each %s round in the preview trace',
    (mode) => {
      const { container, events } = createMultiRoundTrace(mode)
      const { result } = setupAndSend()
      startWorkflow()
      const isLoop = mode === 'loop'

      act(() => {
        const start = isLoop ? capturedCallbacks.onLoopStart : capturedCallbacks.onIterationStart
        const finish = isLoop ? capturedCallbacks.onLoopFinish : capturedCallbacks.onIterationFinish
        start({ data: container })
        for (const { type, data } of events) {
          if (type === 'started') capturedCallbacks.onNodeStarted({ data })
          else capturedCallbacks.onNodeFinished({ data })
        }
        finish({ data: container })
      })

      const traces = result.current.chatList.find((item) => item.isAnswer)!.workflowProcess!.tracing
      const t = withSelectorKey((key: string) => key, 'workflow') as WorkflowTranslate
      const [formatted] = formatNodeList(traces, t)
      const rounds = isLoop ? formatted!.details : getIterationResultList(formatted!, traces)
      expect(rounds?.map(([node]) => node?.inputs.arg1)).toEqual([1, 2, 3])
    },
  )

  it.each([undefined, { parallel_id: 'p1' }])(
    'accumulates agent logs for the matching execution without losing metadata: %j',
    (metadata) => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('agent-node', 'trace-agent-first')
      startNode('agent-node', 'trace-agent', { execution_metadata: metadata })
      const logData = { node_id: 'agent-node', node_execution_id: 'trace-agent' }
      act(() => {
        capturedCallbacks.onAgentLog({
          data: { ...logData, id: 'log-1', data: { text: 'initial' } },
        })
        capturedCallbacks.onAgentLog({
          data: { ...logData, id: 'log-2', data: { text: 'second' } },
        })
        capturedCallbacks.onAgentLog({
          data: { ...logData, id: 'log-1', data: { text: 'updated' } },
        })
      })
      const [first, current] = result.current.chatList.find((item) => item.isAnswer)!
        .workflowProcess!.tracing
      expect(first!.execution_metadata?.agent_log).toBeUndefined()
      expect(current!.execution_metadata).toEqual({
        ...metadata,
        agent_log: [
          { ...logData, message_id: 'log-1', data: { text: 'updated' } },
          { ...logData, message_id: 'log-2', data: { text: 'second' } },
        ],
      })
    },
  )

  it('routes Agent v2 tool snapshots to workflowAgentActivities without touching tracing', () => {
    const { result } = setupAndSend()
    startWorkflow()
    startNode('agent-node', 'trace-agent', { execution_metadata: { parallel_id: 'p1' } })
    act(() => {
      capturedCallbacks.onAgentLog({
        data: {
          node_id: 'agent-node',
          node_execution_id: 'exec-1',
          id: 'run-1:call-1',
          label: 'shell_run',
          status: 'running',
          data: {
            tool_call_id: 'call-1',
            tool_name: 'shell_run',
            tool_input: '{"command":"ls"}',
            tool_output: '',
            node_title: 'Agent',
          },
          metadata: { agent_node_version: '2', kind: 'tool' },
        },
      })
    })
    const answer = result.current.chatList.find(
      (item) => item.isAnswer && !item.isOpeningStatement,
    )!
    expect(answer.workflowAgentActivities).toHaveLength(1)
    expect(answer.workflowAgentActivities![0]).toMatchObject({
      id: 'run-1:call-1',
      node_execution_id: 'exec-1',
      status: 'running',
    })
    const trace = answer.workflowProcess!.tracing[0]!
    expect(trace.execution_metadata).toEqual({ parallel_id: 'p1' })
  })

  describe('onHumanInputRequired', () => {
    it('adds the pending form and pauses only its execution', () => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('human-node', 'prior-form', { node_type: BlockEnum.HumanInput, loop_id: 'loop' })
      act(() => {
        capturedCallbacks.onNodeFinished({
          data: { id: 'prior-form', node_id: 'human-node', status: NodeRunningStatus.Succeeded },
        })
      })
      startNode('human-node', 'form-human-node', {
        node_type: BlockEnum.HumanInput,
        loop_id: 'loop',
      })

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: {
            form_id: 'form-human-node',
            node_id: 'human-node',
            form_token: 'token-1',
            form_content: '{{#$output.answer#}}',
            inputs: [],
          },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.humanInputFormDataList).toHaveLength(1)
      expect(answer!.humanInputFormDataList![0]!.node_id).toBe('human-node')
      expect(answer!.humanInputFormDataList![0]!.form_token).toBe('token-1')
      expect(answer!.workflowProcess!.tracing).toMatchObject([
        { id: 'prior-form', status: NodeRunningStatus.Succeeded },
        { id: 'form-human-node', status: NodeRunningStatus.Paused },
      ])
    })

    it('should update existing form for same node_id', () => {
      const { result } = setupAndSend()
      startWorkflow()
      startNode('human-node', 'trace-human')

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: {
            form_id: 'form-human-node',
            node_id: 'human-node',
            form_token: 'token-1',
            form_content: '{{#$output.answer#}}',
            inputs: [],
          },
        })
      })

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: { form_id: 'form-human-node', node_id: 'human-node', form_token: 'token-2' },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.humanInputFormDataList).toHaveLength(1)
      expect(answer!.humanInputFormDataList![0]!.form_token).toBe('token-2')
    })

    it('should push new form data for different node_id', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: { form_id: 'form-human-node-1', node_id: 'human-node-1', form_token: 'token-1' },
        })
      })

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: { form_id: 'form-human-node-2', node_id: 'human-node-2', form_token: 'token-2' },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.humanInputFormDataList).toHaveLength(2)
      expect(answer!.humanInputFormDataList![0]!.node_id).toBe('human-node-1')
      expect(answer!.humanInputFormDataList![1]!.node_id).toBe('human-node-2')
    })
  })

  describe('onHumanInputFormFilled', () => {
    it('should remove form and add to filled list', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: {
            form_id: 'form-human-node',
            node_id: 'human-node',
            form_token: 'token-1',
            form_content: '{{#$output.answer#}}',
            inputs: [],
          },
        })
      })

      act(() => {
        capturedCallbacks.onHumanInputFormFilled({
          data: {
            form_id: 'form-human-node',
            node_id: 'human-node',
            submitted_data: { answer: 'yes' },
          },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.humanInputFormDataList).toHaveLength(0)
      expect(answer!.humanInputFilledFormDataList).toHaveLength(1)
      expect(answer!.humanInputFilledFormDataList![0]!.node_id).toBe('human-node')
      expect(answer!.humanInputFilledFormDataList![0]!.submitted_data).toEqual({ answer: 'yes' })
      expect(answer!.humanInputFilledFormDataList![0]).toEqual(
        expect.objectContaining({
          form_content: '{{#$output.answer#}}',
          inputs: [],
        }),
      )
    })
  })

  describe('onHumanInputFormTimeout', () => {
    it('should update expiration_time on form data', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onHumanInputRequired({
          data: { form_id: 'form-human-node', node_id: 'human-node', form_token: 'token-1' },
        })
      })

      act(() => {
        capturedCallbacks.onHumanInputFormTimeout({
          data: { form_id: 'form-human-node', node_id: 'human-node', expiration_time: 1735689600 },
        })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      const form = answer!.humanInputFormDataList!.find((f) => f.node_id === 'human-node')
      expect(form!.expiration_time).toBe(1735689600)
    })
  })

  describe('onWorkflowPaused', () => {
    it('keeps the external wait through snapshot reads until a human input pause', () => {
      const { result } = setupAndSend()
      startWorkflow()
      const reasons = [
        { TYPE: 'external_wait', node_id: 'external', execution_id: 'external-execution' },
      ]
      const pausedRun = { id: 'wfr-1', status: 'paused', inputs: {}, outputs: {}, graph: {} }
      const externalExecution = {
        id: 'external-execution',
        node_id: 'external',
        node_type: 'agent',
        status: 'paused',
        process_data: null,
      }
      const workflowProcess = () =>
        result.current.chatList.find((item) => item.isAnswer)?.workflowProcess

      act(() => {
        capturedCallbacks.onWorkflowPaused({ data: { reasons } })
        capturedCallbacks.onExternalWorkflowSnapshot(pausedRun, [externalExecution])
      })
      expect(workflowProcess()).toMatchObject({ status: 'paused', pauseReasons: reasons })

      act(() => {
        capturedCallbacks.onExternalWorkflowSnapshot(pausedRun, [
          { ...externalExecution, process_data: { external_invocation_id: 'invocation-1' } },
          {
            id: 'human-execution',
            node_id: 'approval',
            node_type: 'human-input',
            status: 'paused',
          },
        ])
      })
      expect(workflowProcess()?.status).toBe('paused')
      expect(workflowProcess()?.pauseReasons).toBeUndefined()
    })

    it('should set status to Paused', () => {
      const { result } = setupAndSend()
      startWorkflow()

      act(() => {
        capturedCallbacks.onWorkflowPaused({ data: {} })
      })

      const answer = result.current.chatList.find(
        (item) => item.isAnswer && !item.isOpeningStatement,
      )
      expect(answer!.workflowProcess!.status).toBe('paused')
    })
  })
})
