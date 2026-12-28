import type { SyncDraftCallback } from '@/app/components/workflow/hooks-store/store'
import type { AgentV2NodeType } from '@/app/components/workflow/nodes/agent-v2/types'
import type { IterationNodeType } from '@/app/components/workflow/nodes/iteration/types'
import type { ListFilterNodeType } from '@/app/components/workflow/nodes/list-operator/types'
import type { LoopNodeType } from '@/app/components/workflow/nodes/loop/types'
import type { Node } from '@/app/components/workflow/types'
import type { ExternalAgentWorkflowPreviewNodeData } from '@/features/agent-v2/external-agent/workflow-preview/types'
import type { VarInInspect } from '@/types/workflow'
import { act } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import {
  createEdge,
  createNode,
  createStartNode,
} from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowCanvasHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { buildSubmitData } from '@/app/components/workflow/nodes/_base/components/before-run-form/helpers'
import {
  BlockEnum,
  ErrorHandleMode,
  InputVarType,
  NodeRunningStatus,
  VarType,
} from '@/app/components/workflow/types'
import { sysVarValuesQueryOptions } from '@/service/workflow-queries'
import { TEST_APP_ID } from '@/test/console/ids'
import { createTestQueryClient } from '@/test/query-client'
import { lastRunHooks } from '../use-last-run'

const externalRun = vi.hoisted(() =>
  vi.fn<
    typeof import('@/service/console').consoleClient.apps.byAppId.workflows.draft.nodes.byNodeId.run.post
  >(),
)
const streamEvents = vi.hoisted(() => vi.fn<typeof import('@/service/event-stream').streamEvents>())
vi.mock('@/service/event-stream', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/event-stream')>()),
  streamEvents,
}))
const runIteration = vi.hoisted(() => vi.fn())
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.workflows.draft.nodes.byNodeId.run.post': externalRun,
      'apps.byAppId.workflows.draft.nodes.byNodeId.variables.get': async () => ({ items: [] }),
      'apps.byAppId.workflows.draft.iteration.nodes.byNodeId.run.post': runIteration,
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'spec.schemaDefinitions.get': async () => [],
      'workspaces.current.tools.builtin.get': async () => [],
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.tools.mcp.get': async () => [],
    }),
  }
})

// Checklist validation owns its own suite; this test follows container submission.
vi.mock('../../../../../../hooks/use-checklist', () => ({
  useWorkflowRunValidation: () => ({
    warningNodes: [],
  }),
}))

const useLastRun = lastRunHooks[BlockEnum.Agent]
const useIterationLastRun = lastRunHooks[BlockEnum.Iteration]

describe('useLastRun', () => {
  const agentResource = {
    kind: 'app',
    appId: TEST_APP_ID,
    mode: 'workflow',
    collaborationEnabled: false,
  } as const
  const sourceId = '1794973025371'
  const agentData: AgentV2NodeType = {
    type: BlockEnum.Agent,
    title: 'Agent',
    desc: '',
    agent_node_kind: 'dify_agent',
    version: '2',
    agent_binding: { binding_type: 'roster_agent', agent_id: 'agent-1' },
  }

  // spec: agent-v2-workflow-execution/correct-an-unsupported-task-reference
  it('blocks both paths to a single run even before the checklist updates', async () => {
    const data = { ...agentData, agent_task: 'Review {{#sys.user_id#}} {{#env.secret#}}' }
    const sync = vi.fn()
    const { result } = renderWorkflowCanvasHook(
      () =>
        useLastRun({
          id: 'agent',
          resource: agentResource,
          data,
          defaultRunInputData: {},
          isPaused: false,
        }),
      {
        resource: agentResource,
        nodes: [createNode({ id: 'agent', data })],
        hooksStoreProps: { doSyncWorkflowDraft: sync },
      },
    )
    await act(async () => result.current.handleSingleRun())
    await act(async () => result.current.handleRunWithParams({}))
    expect(sync).not.toHaveBeenCalled()
    expect(externalRun).not.toHaveBeenCalled()
  })

  it.each([BlockEnum.Agent, BlockEnum.AgentV2])(
    'submits a paragraph and an empty optional file list for a built-in %s node',
    async (type) => {
      const withRoutes = type === BlockEnum.AgentV2
      const data: AgentV2NodeType = {
        ...agentData,
        type,
        agent_task: `{{#${sourceId}.context_json#}} {{#${sourceId}.files#}} {{#${sourceId}.context_json#}}`,
        agent_output_routes: {
          enabled: withRoutes,
          routes: [
            { id: 'one', name: 'Check {{#another.eligible#}} using {{#another.context_json#}}' },
            { id: 'two', name: `Use {{#${sourceId}.context_json#}}` },
          ],
        },
      }
      externalRun.mockReset().mockResolvedValue({ id: 'agent-run', status: 'succeeded' })
      const { result } = renderWorkflowCanvasHook(
        () => ({
          ...useLastRun({
            id: 'agent',
            resource: agentResource,
            data,
            defaultRunInputData: {},
            isPaused: false,
          }),
          flow: useStoreApi(),
        }),
        {
          resource: agentResource,
          nodes: [
            createStartNode({
              id: sourceId,
              data: {
                variables: [
                  {
                    variable: 'context_json',
                    label: 'Context',
                    type: InputVarType.paragraph,
                    required: true,
                  },
                  {
                    variable: 'files',
                    label: 'Files',
                    type: InputVarType.multiFiles,
                    required: false,
                  },
                ],
              },
            }),
            createNode({
              id: 'another',
              data: {
                outputs: {
                  context_json: { type: VarType.object },
                  eligible: { type: VarType.boolean },
                },
              },
            }),
            createNode({ id: 'agent', data }),
          ],
          edges: [
            createEdge({ source: sourceId, target: 'another' }),
            createEdge({ source: 'another', target: 'agent' }),
          ],
          hooksStoreProps: {
            doSyncWorkflowDraft: async (_skip, callbacks) => callbacks?.onSuccess?.(),
          },
        },
      )

      await act(async () => result.current.handleSingleRun())
      expect(externalRun).not.toHaveBeenCalled()
      expect(
        result.current.flow
          .getState()
          .getNodes()
          .find(({ id }) => id === 'agent')?.data._isSingleRun,
      ).toBe(true)
      expect(
        result.current.getFilteredExistVarForms(result.current.singleRunParams.forms)[0]?.inputs,
      ).toMatchObject([
        {
          variable: `#${sourceId}.context_json#`,
          label: { nodeName: 'Start', variable: 'context_json' },
          type: InputVarType.paragraph,
          required: true,
        },
        { variable: `#${sourceId}.files#`, type: InputVarType.multiFiles, required: false },
        ...(withRoutes
          ? [
              {
                variable: '#another.eligible#',
                label: { nodeName: 'Node another', variable: 'eligible' },
                type: InputVarType.checkbox,
                required: true,
              },
              {
                variable: '#another.context_json#',
                label: { nodeName: 'Node another', variable: 'context_json' },
                type: InputVarType.json,
                required: true,
              },
            ]
          : []),
      ])

      await act(async () => {
        result.current.setRunInputData({
          [`#${sourceId}.context_json#`]: '{"example": true}',
          ...(withRoutes
            ? { '#another.context_json#': '{"example": false}', '#another.eligible#': false }
            : {}),
        })
      })
      const { submitData, parseErrorJsonField } = buildSubmitData(
        result.current.singleRunParams.forms,
      )
      expect(parseErrorJsonField).toBe('')
      await act(async () => result.current.handleRunWithParams(submitData))

      expect(externalRun).toHaveBeenCalledExactlyOnceWith({
        params: { app_id: agentResource.appId, node_id: 'agent' },
        body: {
          inputs: {
            [`#${sourceId}.context_json#`]: '{"example": true}',
            [`#${sourceId}.files#`]: [],
            ...(withRoutes
              ? { '#another.context_json#': { example: false }, '#another.eligible#': false }
              : {}),
          },
        },
      })
    },
  )

  it.each<{
    draft: string
    value?: VarInInspect['value']
    isTruncated?: boolean
    shouldRun: boolean
  }>([
    { draft: 'complete object containing the field', value: { score: 0 }, shouldRun: true },
    { draft: 'complete object containing an empty field', value: { score: '' }, shouldRun: true },
    { draft: 'complete object missing the field', value: { other: 0 }, shouldRun: false },
    { draft: 'unloaded summary', shouldRun: true },
    { draft: 'truncated preview', value: { other: 0 }, isTruncated: true, shouldRun: true },
  ])(
    'checks a nested selector against the draft cache with $draft',
    async ({ value, isTruncated = false, shouldRun }) => {
      const data: AgentV2NodeType = { ...agentData, agent_task: '{{#producer.result.score#}}' }
      const inspectorVar: VarInInspect = {
        id: 'result',
        name: 'result',
        description: '',
        edited: false,
        is_truncated: isTruncated,
        selector: ['producer', 'result'],
        type: 'node',
        value_type: 'object',
        ...(value === undefined ? {} : { value }),
        visible: true,
      }
      const producer = createNode({
        id: 'producer',
        data: { outputs: { result: { type: VarType.object } } },
      })
      externalRun.mockReset().mockResolvedValue({ id: 'agent-run', status: 'succeeded' })
      const { result } = renderWorkflowCanvasHook(
        () =>
          useLastRun({
            id: 'agent',
            resource: agentResource,
            data,
            defaultRunInputData: {},
            isPaused: false,
          }),
        {
          resource: agentResource,
          nodes: [producer, createNode({ id: 'agent', data })],
          edges: [createEdge({ source: 'producer', target: 'agent' })],
          initialStoreState: {
            nodesWithInspectVars: [
              {
                nodeId: producer.id,
                nodeType: producer.data.type,
                title: producer.data.title,
                nodePayload: producer.data,
                isValueFetched: value !== undefined,
                vars: [inspectorVar],
              },
            ],
          },
          hooksStoreProps: {
            doSyncWorkflowDraft: async (_skip, callbacks) => callbacks?.onSuccess?.(),
          },
        },
      )

      await act(async () => result.current.handleSingleRun())
      const filtered = result.current.getFilteredExistVarForms(result.current.singleRunParams.forms)
      expect(filtered.flatMap(({ inputs }) => inputs.map(({ variable }) => variable))).toEqual(
        shouldRun ? [] : ['#producer.result.score#'],
      )
      const expectedCalls = shouldRun
        ? [[{ params: { app_id: agentResource.appId, node_id: 'agent' }, body: { inputs: {} } }]]
        : []
      expect(externalRun.mock.calls).toEqual(expectedCalls)
    },
  )

  it.each(['result', 'sys.result'])(
    'matches a nested system selector cached as %s',
    async (name) => {
      const data: AgentV2NodeType = {
        ...agentData,
        agent_output_routes: {
          enabled: true,
          routes: [
            { id: 'one', name: 'Use {{#sys.result.score#}}' },
            { id: 'two', name: 'Other' },
          ],
        },
      }
      const queryClient = createTestQueryClient()
      queryClient.setQueryData(sysVarValuesQueryOptions(agentResource).queryKey, {
        items: [
          {
            id: 'result',
            name: 'result',
            description: '',
            selector: ['sys', name],
            type: 'sys',
            value_type: 'object',
            value: { score: 0 },
            visible: true,
            edited: false,
            is_truncated: false,
            full_content: null,
          },
        ],
      })
      externalRun.mockReset().mockResolvedValue({ id: 'agent-run', status: 'succeeded' })
      const { result } = renderWorkflowCanvasHook(
        () =>
          useLastRun({
            id: 'agent',
            resource: agentResource,
            data,
            defaultRunInputData: {},
            isPaused: false,
          }),
        {
          resource: agentResource,
          queryClient,
          nodes: [createNode({ id: 'agent', data })],
          hooksStoreProps: {
            doSyncWorkflowDraft: async (_skip, callbacks) => callbacks?.onSuccess?.(),
          },
        },
      )

      await act(async () => result.current.handleSingleRun())

      expect(result.current.getExistVarValuesInForms(result.current.singleRunParams.forms)).toEqual(
        [{ '#sys.result.score#': true }],
      )
      expect(externalRun).toHaveBeenCalledExactlyOnceWith({
        params: { app_id: agentResource.appId, node_id: 'agent' },
        body: { inputs: {} },
      })
    },
  )

  it('leaves classic Agent tool parameters outside the built-in form', () => {
    const data = {
      type: BlockEnum.Agent,
      title: 'Classic',
      desc: '',
      version: '2',
      agent_task: '{{#producer.context_json#}}',
    }
    const { result } = renderWorkflowCanvasHook(
      () =>
        useLastRun({
          id: 'classic',
          resource: agentResource,
          data,
          defaultRunInputData: {},
          isPaused: false,
        }),
      { resource: agentResource, nodes: [createNode({ id: 'classic', data })] },
    )

    expect(result.current.singleRunParams.forms).toBeUndefined()
  })

  it('locks an external submission while saving, then unlocks it if the draft save is skipped', async () => {
    const data: ExternalAgentWorkflowPreviewNodeData = {
      type: BlockEnum.Agent,
      title: 'External',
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
    let callbacks: SyncDraftCallback | undefined
    let finishSync: (() => void) | undefined
    const save = vi.fn((_skip: unknown, next?: SyncDraftCallback) => {
      callbacks = next
      return new Promise<void>((resolve) => {
        finishSync = resolve
      })
    })
    externalRun.mockReset().mockResolvedValue({
      id: 'execution-1',
      status: 'paused',
      process_data: { external_invocation_id: 'invocation-1' },
    })
    const { result } = renderWorkflowCanvasHook(
      () => ({
        ...useLastRun({
          id: 'external',
          resource: { kind: 'app', appId: 'app-1', mode: 'workflow', collaborationEnabled: false },
          data,
          defaultRunInputData: {},
          isPaused: false,
        }),
        flow: useStoreApi(),
      }),
      {
        nodes: [createNode({ id: 'external', data })],
        hooksStoreProps: { doSyncWorkflowDraft: save },
      },
    )
    await act(async () => {
      await result.current.handleRunWithParams({})
      await result.current.handleRunWithParams({})
    })
    expect(save).toHaveBeenCalledOnce()
    expect(externalRun).not.toHaveBeenCalled()
    expect(
      result.current.flow
        .getState()
        .getNodes()
        .find((node) => node.id === 'external')?.data._singleRunningStatus,
    ).toBe('running')
    await act(async () => {
      callbacks?.onSettled?.()
      finishSync?.()
    })
    expect(externalRun).not.toHaveBeenCalled()
    await act(async () => {
      await result.current.handleRunWithParams({})
    })
    expect(save).toHaveBeenCalledTimes(2)
    await act(async () => {
      callbacks?.onSuccess?.()
      callbacks?.onSettled?.()
      finishSync?.()
    })
    expect(externalRun).toHaveBeenCalledOnce()
    expect(
      result.current.flow
        .getState()
        .getNodes()
        .find((node) => node.id === 'external')?.data._singleRunningStatus,
    ).toBe('paused')
  })

  it('submits list inputs from the real container form using selector keys', async () => {
    const child: Node<ListFilterNodeType> = {
      id: 'list',
      parentId: 'iteration',
      position: { x: 0, y: 0 },
      data: {
        type: BlockEnum.ListFilter,
        title: 'List',
        desc: '',
        variable: ['source', 'items'],
        var_type: VarType.arrayNumber,
        item_var_type: VarType.number,
        filter_by: {
          enabled: true,
          conditions: [{ key: '', comparison_operator: '≥', value: '{{#source.minimum#}}' }],
        },
        extract_by: { enabled: true, serial: '{{#source.serial#}}' },
        order_by: { enabled: false, key: '', value: 'asc' },
        limit: { enabled: false },
      },
    }
    const data: IterationNodeType = {
      type: BlockEnum.Iteration,
      title: 'Iteration',
      desc: '',
      start_node_id: 'iteration-start',
      iterator_selector: ['source', 'items'],
      iterator_input_type: VarType.arrayNumber,
      output_selector: ['list', 'result'],
      output_type: VarType.arrayNumber,
      is_parallel: false,
      parallel_nums: 1,
      error_handle_mode: ErrorHandleMode.Terminated,
      flatten_output: false,
      _children: [{ nodeId: 'list', nodeType: BlockEnum.ListFilter }],
      _isShowTips: false,
    }
    const { result } = renderWorkflowCanvasHook(
      () => ({
        ...useIterationLastRun({
          id: 'iteration',
          resource: {
            kind: 'app',
            collaborationEnabled: false,
            appId: 'flow-id',
            mode: 'workflow',
          },
          data,
          defaultRunInputData: {},
          isPaused: false,
        }),
        flow: useStoreApi(),
      }),
      {
        resource: { kind: 'app', collaborationEnabled: false, appId: 'flow-id', mode: 'workflow' },
        nodes: [
          createNode({
            id: 'source',
            data: {
              type: BlockEnum.Code,
              outputs: {
                items: { type: VarType.arrayNumber },
                minimum: { type: VarType.number },
                serial: { type: VarType.number },
              },
            },
          }),
          createNode({ id: 'iteration', data }),
          createNode({
            id: 'iteration-start',
            parentId: 'iteration',
            data: { type: BlockEnum.IterationStart },
          }),
          child,
        ],
        edges: [
          createEdge({ source: 'source', target: 'iteration' }),
          createEdge({ source: 'iteration-start', target: 'list' }),
        ],
        hooksStoreProps: {
          doSyncWorkflowDraft: async (_skip, callbacks) => callbacks?.onSuccess?.(),
        },
      },
    )

    await act(async () => {
      await result.current.handleRunWithParams({
        'source.items': [1, 2],
        'source.minimum': 0,
        'source.serial': 1,
        'iteration.input_selector': [1, 2],
      })
    })

    expect(streamEvents).toHaveBeenCalledWith(expect.any(Function), expect.any(Object))
    const options = {
      signal: new AbortController().signal,
      context: { stream: true },
    } as const
    await streamEvents.mock.lastCall![0](options)
    expect(runIteration).toHaveBeenCalledWith(
      {
        params: { app_id: 'flow-id', node_id: 'iteration' },
        body: {
          inputs: {
            'list.#source.items#': [1, 2],
            'list.#source.minimum#': 0,
            'list.#source.serial#': 1,
            'iteration.input_selector': [1, 2],
          },
        },
      },
      options,
    )
    expect(
      result.current.flow
        .getState()
        .getNodes()
        .find((node) => node.id === 'iteration')?.data._singleRunningStatus,
    ).toBe(NodeRunningStatus.Running)
  })

  it.each([BlockEnum.Iteration, BlockEnum.Loop])(
    'marks a paused %s single run as paused instead of staying running',
    async (containerType) => {
      streamEvents.mockClear()
      const useContainerLastRun = lastRunHooks[containerType]
      const isIteration = containerType === BlockEnum.Iteration
      const data: IterationNodeType | LoopNodeType = isIteration
        ? {
            type: BlockEnum.Iteration,
            title: 'Iteration',
            desc: '',
            start_node_id: 'container-start',
            iterator_selector: ['source', 'items'],
            iterator_input_type: VarType.arrayNumber,
            output_selector: ['source', 'items'],
            output_type: VarType.arrayNumber,
            is_parallel: false,
            parallel_nums: 1,
            error_handle_mode: ErrorHandleMode.Terminated,
            flatten_output: false,
            _children: [],
            _isShowTips: false,
          }
        : {
            type: BlockEnum.Loop,
            title: 'Loop',
            desc: '',
            start_node_id: 'container-start',
            loop_count: 2,
            error_handle_mode: ErrorHandleMode.Terminated,
            _children: [],
            _isShowTips: false,
          }
      const resource = {
        kind: 'app',
        collaborationEnabled: false,
        appId: 'flow-id',
        mode: 'workflow',
      } as const
      const { result } = renderWorkflowCanvasHook(
        () => ({
          ...useContainerLastRun({
            id: 'container',
            resource,
            data,
            defaultRunInputData: {},
            isPaused: false,
          }),
          flow: useStoreApi(),
        }),
        {
          resource,
          nodes: [
            createNode({
              id: 'source',
              data: {
                type: BlockEnum.Code,
                outputs: { items: { type: VarType.arrayNumber } },
              },
            }),
            createNode({ id: 'container', data }),
          ],
          edges: [createEdge({ source: 'source', target: 'container' })],
          hooksStoreProps: {
            doSyncWorkflowDraft: async (_skip, callbacks) => callbacks?.onSuccess?.(),
          },
        },
      )

      await act(async () => {
        await result.current.handleRun({})
      })
      const handlers = streamEvents.mock.lastCall![1] as Record<
        string,
        ((params?: unknown) => void) | undefined
      >
      expect(handlers.onWorkflowPaused).toBeDefined()
      await act(async () => {
        handlers.onWorkflowStarted?.()
        handlers.onWorkflowPaused?.()
      })

      expect(
        result.current.flow
          .getState()
          .getNodes()
          .find((node) => node.id === 'container')?.data._singleRunningStatus,
      ).toBe(NodeRunningStatus.Paused)
      expect(result.current.runResult?.status).toBe(NodeRunningStatus.Paused)
    },
  )
})
