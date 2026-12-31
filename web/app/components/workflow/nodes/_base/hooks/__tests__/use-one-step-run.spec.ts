import type { AgentV2NodeType } from '@/app/components/workflow/nodes/agent-v2/types'
import type { HumanInputV2NodeType } from '@/app/components/workflow/nodes/human-input-v2/types'
import type { ExternalAgentWorkflowPreviewNodeData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { ORPCError } from '@orpc/client'
import { act, render, screen, waitFor } from '@testing-library/react'
import { createElement } from 'react'
import { useReactFlow } from 'reactflow'
import {
  createEdge,
  createNode,
  createNodeTracing,
  createStartNode,
} from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowHook as renderHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { useNodeDataUpdate } from '@/app/components/workflow/hooks/use-node-data-update'
import {
  BlockEnum,
  InputVarType,
  NodeRunningStatus,
  VarType,
} from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { consoleClient } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { route, setupFakeApi, sseResponse } from '@/test/fake-api'
import useOneStepRun from '../use-one-step-run'

const mockHitlIm = vi.hoisted(() => ({ enabled: true }))

vi.mock('@/config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/config')>()),
  get ENABLE_HITL_IM() {
    return mockHitlIm.enabled
  },
}))

vi.mock('@/app/components/base/amplitude/utils', () => ({
  trackEvent: vi.fn(),
}))

const { runTrigger, runExternal } = vi.hoisted(() => ({
  runExternal: vi.fn<typeof consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.run.post>(),
  runTrigger:
    vi.fn<typeof consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post>(),
}))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses, withConsoleClientResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post': runTrigger,
      'apps.byAppId.workflows.draft.nodes.byNodeId.run.post': runExternal,
      'apps.byAppId.workflows.draft.nodes.byNodeId.variables.get': async () => ({ items: [] }),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'spec.schemaDefinitions.get': async () => [],
      'apps.byAppId.workflows.draft.systemVariables.get': async () => ({ items: [] }),
      'apps.byAppId.workflows.draft.conversationVariables.get': async () => ({ items: [] }),
      'workspaces.current.tools.builtin.get': async () => [],
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.tools.mcp.get': async () => [],
    }),
  }
})

const renderUseOneStepRun = (type: BlockEnum = BlockEnum.IfElse) => {
  render(createElement(AppToaster))
  const nodes = [
    createStartNode({ id: 'start', data: { variables: [] } }),
    createNode({ id: 'if-else-node', data: { type, title: 'Test node' } }),
  ]
  const edges = [createEdge({ source: 'start', target: 'if-else-node' })]
  return renderHook(
    () =>
      useOneStepRun({
        id: 'if-else-node',
        resource: { kind: 'app', collaborationEnabled: false, appId: 'app-id', mode: 'workflow' },

        data: {
          type,
          title: 'IF/ELSE',
          desc: '',
        },
        defaultRunInputData: {},
        isRunAfterSingleRun: false,
        isPaused: false,
      }),
    {
      resource: { kind: 'app', collaborationEnabled: false, appId: 'app-id', mode: 'workflow' },
      nodes,
      edges,
      historyStore: { nodes, edges },
    },
  )
}

const originalUrl = window.location.href

describe('useOneStepRun single-run input vars', () => {
  beforeEach(() => {
    mockHitlIm.enabled = true
    runTrigger.mockReset()
    window.history.replaceState(null, '', '/app/app-id/workflow')
  })
  afterEach(async () => {
    window.history.replaceState(null, '', originalUrl)
    vi.restoreAllMocks()
    await act(async () => toast.dismiss())
  })

  it('retains the native Agent POST result of the first single run', async () => {
    const data: AgentV2NodeType = {
      type: BlockEnum.AgentV2,
      title: 'Agent',
      desc: '',
      version: '2',
      agent_node_kind: 'dify_agent',
    }
    const execution = {
      id: 'first-execution',
      node_id: 'agent',
      node_type: BlockEnum.Agent,
      status: NodeRunningStatus.Succeeded,
      execution_metadata: {
        agent_log: {
          input_text_truncations: [
            {
              selector: ['start', 'body'],
              original_characters: 4001,
              limit: 4000,
              sent_characters: 4000,
            },
          ],
        },
      },
    }
    runExternal.mockResolvedValueOnce(execution)
    const resource = {
      kind: 'app',
      appId: 'app-id',
      mode: 'workflow',
      collaborationEnabled: false,
    } as const
    const { result } = renderHook(
      () =>
        useOneStepRun({
          id: 'agent',
          resource,
          data,
          defaultRunInputData: {},
          isRunAfterSingleRun: false,
          isPaused: false,
        }),
      { resource, nodes: [createNode({ id: 'agent', data })] },
    )

    await act(async () => {
      await result.current.handleRun({})
    })

    expect(result.current.runResult).toMatchObject(execution)
  })

  it('preserves the asynchronous external execution status and never pretends local Stop cancelled the remote task', async () => {
    const data: ExternalAgentWorkflowPreviewNodeData = {
      type: BlockEnum.Agent,
      title: 'External agent',
      desc: '',
      version: '2',
      agent_node_kind: 'external_a2a',
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: 'agent-1',
        binding_epoch: 'epoch-1',
      },
      agent_task: 'Review',
      agent_declared_outputs: [],
    }
    runExternal.mockReset().mockResolvedValue({
      id: 'execution-1',
      status: 'paused',
      process_data: { external_invocation_id: 'invocation-1' },
    })
    const nodes = [createNode({ id: 'external', data })]
    const { result } = renderHook(
      () => ({
        run: useOneStepRun({
          id: 'external',
          resource: { kind: 'app', appId: 'app-id', mode: 'workflow', collaborationEnabled: false },
          data,
          defaultRunInputData: {},
          isRunAfterSingleRun: true,
          isPaused: false,
        }),
        flow: useReactFlow(),
      }),
      {
        resource: { kind: 'app', appId: 'app-id', mode: 'workflow', collaborationEnabled: false },
        nodes,
      },
    )
    await act(async () => {
      await result.current.run.handleRun({})
    })
    expect(runExternal).toHaveBeenCalledOnce()
    expect(result.current.run.runResult?.status).toBe('paused')
    expect(result.current.flow.getNode('external')?.data._singleRunningStatus).toBe(
      NodeRunningStatus.Paused,
    )
    act(() => result.current.run.handleStop())
    expect(result.current.flow.getNode('external')?.data._singleRunningStatus).toBe(
      NodeRunningStatus.Paused,
    )
  })

  it('does not submit twice or let a prior binding overwrite the current execution', async () => {
    const resource = {
      kind: 'app',
      appId: 'app-id',
      mode: 'workflow',
      collaborationEnabled: false,
    } as const
    const first: ExternalAgentWorkflowPreviewNodeData = {
      type: BlockEnum.AgentV2,
      title: 'External agent',
      desc: '',
      version: '2',
      agent_node_kind: 'external_a2a',
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: 'agent-1',
        binding_epoch: 'epoch-1',
      },
      agent_task: 'Review',
    }
    const next: ExternalAgentWorkflowPreviewNodeData = {
      ...first,
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: 'agent-2',
        binding_epoch: 'epoch-2',
      },
    }
    const firstResponse = createDeferred<Awaited<ReturnType<typeof runExternal>>>()
    runExternal
      .mockReset()
      .mockReturnValueOnce(firstResponse.promise)
      .mockResolvedValueOnce({
        id: 'execution-2',
        status: 'paused',
        process_data: { external_invocation_id: 'invocation-2' },
      })
    const { result, rerender } = renderHook(
      ({ data }) => ({
        run: useOneStepRun({
          id: 'external',
          resource,
          data,
          defaultRunInputData: {},
          isRunAfterSingleRun: true,
          isPaused: false,
        }),
        flow: useReactFlow(),
        ...useNodeDataUpdate(),
      }),
      {
        resource,
        nodes: [createNode({ id: 'external', data: first })],
        initialProps: { data: first },
      },
    )

    let firstRun: Promise<unknown> | undefined
    await act(async () => {
      firstRun = result.current.run.handleRun({})
      await expect(result.current.run.handleRun({})).resolves.toBe(false)
    })
    expect(runExternal).toHaveBeenCalledTimes(1)

    act(() => result.current.handleNodeDataUpdate({ id: 'external', data: next }))
    rerender({ data: next })
    await act(async () => {
      await result.current.run.handleRun({})
      firstResponse.resolve({
        id: 'execution-1',
        status: 'succeeded',
        process_data: { external_invocation_id: 'invocation-1' },
      })
      await firstRun
    })

    expect(runExternal).toHaveBeenCalledTimes(2)
    expect(result.current.run.runResult?.id).toBe('execution-2')
    expect(result.current.flow.getNode('external')?.data).toMatchObject({
      agent_binding: next.agent_binding,
      _singleRunningStatus: NodeRunningStatus.Paused,
      _externalSingleRunExecutionId: 'execution-2',
    })
  })

  it('ignores a late single-run response after the graph has already changed bindings', async () => {
    const resource = {
      kind: 'app',
      appId: 'app-id',
      mode: 'workflow',
      collaborationEnabled: false,
    } as const
    const data: ExternalAgentWorkflowPreviewNodeData = {
      type: BlockEnum.AgentV2,
      title: 'External agent',
      desc: '',
      version: '2',
      agent_node_kind: 'external_a2a',
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: 'agent-1',
        binding_epoch: 'epoch-1',
      },
    }
    const response = createDeferred<Awaited<ReturnType<typeof runExternal>>>()
    runExternal.mockReset().mockReturnValueOnce(response.promise)
    const { result } = renderHook(
      () => ({
        run: useOneStepRun({
          id: 'external',
          resource,
          data,
          defaultRunInputData: {},
          isRunAfterSingleRun: true,
          isPaused: false,
        }),
        flow: useReactFlow(),
        ...useNodeDataUpdate(),
      }),
      { resource, nodes: [createNode({ id: 'external', data })] },
    )

    let pendingRun: Promise<unknown> | undefined
    act(() => {
      pendingRun = result.current.run.handleRun({})
    })
    expect(runExternal).toHaveBeenCalledOnce()
    expect(result.current.flow.getNode('external')?.data._singleRunningStatus).toBe(
      NodeRunningStatus.Running,
    )

    const newBinding = {
      binding_type: 'roster_agent',
      agent_id: 'agent-2',
      binding_epoch: 'epoch-2',
    }
    await act(async () => {
      result.current.handleNodeDataUpdate({
        id: 'external',
        data: { agent_binding: newBinding, _singleRunningStatus: undefined },
      })
      response.resolve({
        id: 'execution-1',
        status: 'paused',
        process_data: { external_invocation_id: 'invocation-1' },
      })
      await pendingRun
    })

    const currentData = result.current.flow.getNode('external')?.data
    expect(currentData).toMatchObject({ agent_binding: newBinding })
    expect(currentData?._singleRunningStatus).toBeUndefined()
    expect(currentData?._externalSingleRunExecutionId).toBeUndefined()
    expect(result.current.run.runResult).toBeNull()
  })

  it('uses value_type when the variable cannot be resolved from output vars', () => {
    const { result } = renderUseOneStepRun()

    const inputs = result.current.toVarInputs([
      {
        variable: '#start.amount#',
        value_selector: ['start', 'amount'],
        value_type: VarType.number,
      },
    ])

    expect(inputs).toMatchObject([
      {
        variable: '#start.amount#',
        type: InputVarType.number,
      },
    ])
  })

  it('resolves global system vars by full variable name', async () => {
    const { result } = renderUseOneStepRun()
    await waitFor(() =>
      expect(result.current.varSelectorsToVarInputs([['sys', 'timestamp']])).toMatchObject([
        { variable: '#sys.timestamp#', type: InputVarType.number },
      ]),
    )
  })

  async function runTriggerNode(type: BlockEnum) {
    const run = vi.mocked(
      consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post,
    )
    run.mockResolvedValueOnce({ id: 'execution-1', status: 'succeeded' })
    const { result } = renderUseOneStepRun(type)
    await act(async () => {
      await result.current.handleRun({})
    })
    expect(run.mock.calls[0]?.[0]).toEqual({
      params: { app_id: 'app-id', node_id: 'if-else-node' },
    })
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    return run
  }

  it('runs TriggerSchedule with the app identity', async () => {
    const run = await runTriggerNode(BlockEnum.TriggerSchedule)
    expect(run.mock.calls[0]?.[1]?.signal).toBeUndefined()
  })

  it.each([BlockEnum.TriggerWebhook, BlockEnum.TriggerPlugin])(
    'runs %s with the app identity and supports aborting polling requests',
    async (type) => {
      const run = await runTriggerNode(type)
      expect(run.mock.calls[0]?.[1]?.signal).toBeInstanceOf(AbortSignal)
    },
  )

  it.each([BlockEnum.TriggerWebhook, BlockEnum.TriggerPlugin])(
    'aborts the pending %s request when listening stops',
    async (type) => {
      const run = vi.mocked(
        consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post,
      )
      run.mockImplementationOnce(
        (_input, options) =>
          new Promise((_resolve, reject) => {
            options?.signal?.addEventListener(
              'abort',
              () => reject(new DOMException('Aborted', 'AbortError')),
              { once: true },
            )
          }),
      )
      const { result, store } = renderUseOneStepRun(type)
      await act(async () => {
        const pendingRun = result.current.handleRun({})
        result.current.handleStop()
        expect(await pendingRun).toBe(false)
      })
      expect(run.mock.calls[0]?.[1]?.signal?.aborted).toBe(true)
      expect(store.getState()).toMatchObject({
        isListening: false,
        listeningTriggerNodeId: null,
        listeningTriggerNodeIds: [],
      })
      expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    },
  )

  it.each([BlockEnum.TriggerSchedule, BlockEnum.TriggerWebhook, BlockEnum.TriggerPlugin])(
    'reports a %s business failure once before stopping the run',
    async (type) => {
      runTrigger.mockResolvedValueOnce({
        id: 'execution-1',
        status: 'error',
        message: 'Trigger rejected',
      })
      const notifyError = vi.spyOn(toast, 'error')
      vi.spyOn(console, 'error').mockImplementation(() => {})
      const { result, store } = renderUseOneStepRun(type)

      await act(async () => {
        expect(await result.current.handleRun({})).toBe(false)
      })

      expect(await screen.findByText('Trigger rejected')).toBeInTheDocument()
      expect(notifyError).toHaveBeenCalledExactlyOnceWith('Trigger rejected')
      expect(store.getState().isListening).toBe(false)
    },
  )

  it.each([BlockEnum.TriggerSchedule, BlockEnum.TriggerWebhook, BlockEnum.TriggerPlugin])(
    'reports a %s request failure once',
    async (type) => {
      runTrigger.mockRejectedValueOnce(
        createHttpError(
          { status: 400, statusText: '', headers: new Headers() },
          { message: 'Trigger misconfigured' },
        ),
      )
      const notifyError = vi.spyOn(toast, 'error')
      vi.spyOn(console, 'error').mockImplementation(() => {})
      const { result } = renderUseOneStepRun(type)

      await act(async () => {
        expect(await result.current.handleRun({})).toBe(false)
      })

      expect(notifyError).toHaveBeenCalledExactlyOnceWith('Trigger misconfigured')
    },
  )

  it('preserves the plugin request error and metadata when reporting a failed run', async () => {
    const error = new ORPCError('forbidden', {
      status: 403,
      message: 'Plugin access denied',
      data: { reason: 'PLUGIN_ACCESS_DENIED' },
      cause: { headers: new Headers({ 'X-Request-Id': 'plugin-run-1' }) },
    })
    vi.mocked(
      consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.trigger.run.post,
    ).mockRejectedValueOnce(error)
    const reportError = vi.spyOn(console, 'error').mockImplementation(() => {})
    const { result } = renderUseOneStepRun(BlockEnum.TriggerPlugin)

    await act(async () => {
      expect(await result.current.handleRun({})).toBe(false)
    })

    expect(await screen.findByText('Plugin access denied')).toBeInTheDocument()
    expect(reportError).toHaveBeenCalledWith(error)
  })
  it.each([true, false])(
    'validates a V2 human-input step against the release gate (enabled: %s)',
    (enabled) => {
      mockHitlIm.enabled = enabled
      const { result } = renderHook(() =>
        useOneStepRun<HumanInputV2NodeType>({
          id: 'human-v2',
          resource: { kind: 'app', collaborationEnabled: false, appId: 'app-id', mode: 'workflow' },

          data: {
            type: BlockEnum.HumanInput,
            title: 'Review',
            desc: '',
            version: '2',
            recipients_spec: [{ type: 'initiator' }],
            message_template: { subject: 'Review request', body: 'Please review {{#url#}}' },
            debug_mode: { enabled: false, channels: [] },
            form_content: 'Please approve',
            inputs: [],
            user_actions: [{ id: 'approve', title: 'Approve', button_style: 'primary' }],
            timeout: 36,
            timeout_unit: 'hour',
          },
          defaultRunInputData: {},
          isRunAfterSingleRun: false,
          isPaused: false,
        }),
      )
      expect(result.current.checkValid()).toEqual(
        enabled
          ? { isValid: true, errorMessage: '' }
          : { isValid: false, errorMessage: 'workflow.nodes.humanInputV2.disabled' },
      )
    },
  )
})

describe('useOneStepRun container single run (issue #46165)', () => {
  const fake = setupFakeApi({})
  beforeEach(() => {
    window.history.replaceState(null, '', '/app/app-id/workflow')
  })
  afterEach(async () => {
    vi.restoreAllMocks()
    await act(async () => toast.dismiss())
  })

  it.each([BlockEnum.Iteration, BlockEnum.Loop])(
    'records the completion event in the %s single-run trace',
    async (type) => {
      const started = createNodeTracing({
        id: 'container-execution',
        node_id: 'if-else-node',
        node_type: type,
        status: NodeRunningStatus.Running,
      })
      const child = createNodeTracing({
        id: 'child-execution',
        node_id: 'child-node',
        status: NodeRunningStatus.Succeeded,
        execution_metadata: {
          total_tokens: 0,
          total_price: 0,
          currency: 'USD',
          ...(type === BlockEnum.Iteration
            ? { iteration_id: 'if-else-node', iteration_index: 0 }
            : { loop_id: 'if-else-node', loop_index: 0 }),
        },
      })
      const completed = {
        ...started,
        status: NodeRunningStatus.Succeeded,
        elapsed_time: 1.25,
        outputs: { output: ['done'] },
      }
      fake.use({
        routes: [
          route('POST', 'console', `/apps/:appId/workflows/draft/${type}/nodes/:nodeId/run`, () =>
            sseResponse([
              { event: `${type}_started`, data: started },
              { event: 'node_started', data: child },
              { event: 'node_finished', data: child },
              { event: `${type}_completed`, data: completed },
              { event: 'workflow_finished', data: { created_by: { name: 'Tester' } } },
            ]),
          ),
        ],
      })
      const { result } = renderUseOneStepRun(type)

      await act(async () => result.current.handleRun({}))

      await waitFor(() =>
        expect(
          type === BlockEnum.Iteration
            ? result.current.iterationRunResult
            : result.current.loopRunResult,
        ).toHaveLength(2),
      )
      await act(async () => new Promise((resolve) => setTimeout(resolve, 50)))
      const trace =
        type === BlockEnum.Iteration
          ? result.current.iterationRunResult
          : result.current.loopRunResult
      expect(trace[0]).toEqual(
        expect.objectContaining({
          id: started.id,
          status: completed.status,
          elapsed_time: completed.elapsed_time,
          outputs: completed.outputs,
        }),
      )
    },
  )
})
