import type { SchemaDefinitionItemResponse } from '@dify/contracts/api/console/spec/types.gen'
import type { VarInInspect } from '@/types/workflow'
import { act, waitFor } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import {
  conversationVarValuesQueryOptions,
  sysVarValuesQueryOptions,
} from '@/service/workflow-queries'
import { createTestQueryClient } from '@/test/query-client'
import { createEdge, createNode } from '../../__tests__/fixtures'
import { renderWorkflowCanvasHook } from '../../__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus, VarType } from '../../types'
import { useInspectVarsCrudCommon } from '../use-inspect-vars-crud-common'

const mockResetInspectorVar = vi.hoisted(() => vi.fn())
const mockDeleteInspectVar = vi.hoisted(() => vi.fn())
const mockDeleteNodeInspectorVars = vi.hoisted(() => vi.fn())
const mockFetchNodeInspectVars = vi.hoisted(() => vi.fn())
const mockDoDeleteAllInspectorVars = vi.hoisted(() => vi.fn())

const schemaTypeDefinitions: SchemaDefinitionItemResponse[] = [
  {
    name: 'simple',
    label: 'Simple',
    schema: {
      properties: {},
    },
  },
]

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleClientResponses, withConsoleResponses } =
    await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleClient: withConsoleClientResponses(actual.consoleClient, {
      'apps.byAppId.workflows.draft.variables.byVariableId.reset.put': (input: unknown) =>
        mockResetInspectorVar(input),
      'apps.byAppId.workflows.draft.variables.byVariableId.delete': (input: unknown) =>
        mockDeleteInspectVar(input),
      'apps.byAppId.workflows.draft.nodes.byNodeId.variables.delete': (input: unknown) =>
        mockDeleteNodeInspectorVars(input),
      'apps.byAppId.workflows.draft.variables.delete': (input: unknown) =>
        mockDoDeleteAllInspectorVars(input),
    }),
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.tools.builtin.get': async () => [],
      'workspaces.current.tools.api.get': async () => [],
      'workspaces.current.tools.workflow.get': async () => [],
      'workspaces.current.tools.mcp.get': async () => [],
    }),
  }
})

vi.mock('@/service/workflow', () => ({
  fetchNodeInspectVars: (...args: unknown[]) => mockFetchNodeInspectVars(...args),
}))

const createInspectVar = (overrides: Partial<VarInInspect> = {}): VarInInspect => ({
  id: 'var-1',
  type: 'node',
  name: 'answer',
  description: 'Answer',
  selector: ['node-1', 'answer'],
  value_type: VarType.string,
  value: 'hello',
  edited: false,
  visible: true,
  is_truncated: false,
  full_content: {
    size_bytes: 5,
    download_url: 'https://example.com/answer.txt',
  },
  ...overrides,
})

const appResource = {
  kind: 'app',
  appId: 'app-1',
  mode: 'workflow',
  collaborationEnabled: false,
} as const

// The workflow wrapper seeds both app variable queries; return their invalidation state.
const variableQueryState = (queryClient: ReturnType<typeof createTestQueryClient>) => ({
  conversation: queryClient.getQueryState(conversationVarValuesQueryOptions(appResource).queryKey)
    ?.isInvalidated,
  system: queryClient.getQueryState(sysVarValuesQueryOptions(appResource).queryKey)?.isInvalidated,
})

const nodes = [
  createNode({
    id: 'node-1',
    data: {
      type: BlockEnum.Code,
      title: 'Code',
      desc: '',
      outputs: { answer: { type: VarType.string } },
      _runningStatus: NodeRunningStatus.Succeeded,
      _waitingRun: true,
    },
  }),
]

describe('useInspectVarsCrudCommon', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  it('invalidates cached system vars without refetching node values for system selectors', async () => {
    const queryClient = createTestQueryClient()
    const { result } = renderWorkflowCanvasHook(() => useInspectVarsCrudCommon(), {
      nodes,
      queryClient,
      initialStoreState: {
        dataSourceList: [],
      },
    })

    await act(async () => {
      await result.current.fetchInspectVarValue(['sys', 'query'], schemaTypeDefinitions)
    })

    expect(variableQueryState(queryClient)).toEqual({ conversation: false, system: true })
    expect(mockFetchNodeInspectVars).not.toHaveBeenCalled()
  })

  it('fetches node inspect vars, preserves output values, and marks the node as fetched', async () => {
    mockFetchNodeInspectVars.mockResolvedValue([createInspectVar()])

    const { result, store } = renderWorkflowCanvasHook(() => useInspectVarsCrudCommon(), {
      nodes,
      initialStoreState: {
        dataSourceList: [],
        nodesWithInspectVars: [
          {
            nodeId: 'node-1',
            nodePayload: {
              type: BlockEnum.Code,
              title: 'Code',
              desc: '',
            },
            nodeType: BlockEnum.Code,
            title: 'Code',
            vars: [],
          },
        ],
      },
    })

    await act(async () => {
      await result.current.fetchInspectVarValue(['node-1', 'answer'], schemaTypeDefinitions)
    })

    await waitFor(() => {
      expect(mockFetchNodeInspectVars).toHaveBeenCalledWith(
        { kind: 'app', appId: 'app-1', mode: 'workflow', collaborationEnabled: false },
        'node-1',
      )
      expect(store.getState().nodesWithInspectVars[0]).toMatchObject({
        nodeId: 'node-1',
        isValueFetched: true,
        vars: [
          expect.objectContaining({
            id: 'var-1',
            schemaType: '',
          }),
        ],
      })
    })
  })

  it('deletes all inspect vars, invalidates cached values, and clears edge running state', async () => {
    mockDoDeleteAllInspectorVars.mockResolvedValue(undefined)
    const queryClient = createTestQueryClient()

    const { result, store } = renderWorkflowCanvasHook(
      () => ({ ...useInspectVarsCrudCommon(), flow: useStoreApi() }),
      {
        queryClient,
        nodes: [...nodes, createNode({ id: 'target' })],
        edges: [
          createEdge({
            id: 'edge',
            source: 'node-1',
            target: 'target',
            data: {
              _sourceRunningStatus: NodeRunningStatus.Succeeded,
              _targetRunningStatus: NodeRunningStatus.Running,
              _waitingRun: true,
            },
          }),
        ],
        initialStoreState: {
          nodesWithInspectVars: [
            {
              nodeId: 'node-1',
              nodePayload: {
                type: BlockEnum.Code,
                title: 'Code',
                desc: '',
              },
              nodeType: BlockEnum.Code,
              title: 'Code',
              vars: [createInspectVar()],
            },
          ],
        },
      },
    )

    await act(async () => {
      await result.current.deleteAllInspectorVars()
    })

    expect(mockDoDeleteAllInspectorVars).toHaveBeenCalledTimes(1)
    expect(mockDoDeleteAllInspectorVars).toHaveBeenCalledWith({ params: { app_id: 'app-1' } })
    expect(variableQueryState(queryClient)).toEqual({ conversation: true, system: true })
    expect(result.current.flow.getState().edges).toMatchObject([
      {
        id: 'edge',
        source: 'node-1',
        target: 'target',
        data: {
          _sourceRunningStatus: undefined,
          _targetRunningStatus: undefined,
          _waitingRun: false,
        },
      },
    ])
    expect(store.getState().nodesWithInspectVars).toEqual([])
  })
  it.each(['variable', 'node'] as const)(
    'keeps inspected values when %s deletion fails and removes them only after success',
    async (target) => {
      const { result, store } = renderWorkflowCanvasHook(
        () => ({ ...useInspectVarsCrudCommon(), flow: useStoreApi() }),
        { nodes },
      )
      act(() =>
        result.current.appendNodeInspectVars(
          'node-1',
          [createInspectVar()],
          [createNode({ id: 'node-1', data: { type: BlockEnum.Code } })],
        ),
      )
      expect(result.current.flow.getState().getNodes()[0]?.data).toMatchObject({
        _runningStatus: undefined,
        _waitingRun: false,
      })
      const deleteRequest =
        target === 'variable' ? mockDeleteInspectVar : mockDeleteNodeInspectorVars
      const deleteValues = () =>
        target === 'variable'
          ? result.current.deleteInspectVar('node-1', 'var-1')
          : result.current.deleteNodeInspectorVars('node-1')
      deleteRequest.mockRejectedValueOnce(new Error('Delete failed'))
      await act(async () => {
        await expect(deleteValues()).resolves.toBeUndefined()
      })
      expect(store.getState().nodesWithInspectVars[0]?.vars).toEqual([createInspectVar()])
      deleteRequest.mockResolvedValueOnce(undefined)
      await act(async () => {
        await deleteValues()
      })
      expect(store.getState().nodesWithInspectVars.flatMap((node) => node.vars ?? [])).toEqual([])
    },
  )

  it('removes a variable reset with no historical value and preserves neighboring schemas', async () => {
    const { result, store } = renderWorkflowCanvasHook(
      () => ({ ...useInspectVarsCrudCommon(), flow: useStoreApi() }),
      { nodes },
    )
    const neighbor = createInspectVar({ id: 'var-2', name: 'other', schemaType: '' })
    act(() =>
      result.current.appendNodeInspectVars(
        'node-1',
        [createInspectVar(), neighbor],
        [createNode({ id: 'node-1', data: { type: BlockEnum.Code } })],
      ),
    )
    mockResetInspectorVar.mockResolvedValueOnce(undefined)
    await act(async () => {
      await result.current.resetToLastRunVar('node-1', 'var-1')
    })
    expect(store.getState().nodesWithInspectVars[0]?.vars).toEqual([neighbor])
    expect(mockFetchNodeInspectVars).not.toHaveBeenCalled()
  })

  it('preserves the edited draft value and edited flag when reset rejects', async () => {
    const { result, store } = renderWorkflowCanvasHook(
      () => ({ ...useInspectVarsCrudCommon(), flow: useStoreApi() }),
      { nodes },
    )
    const editedSecret = createInspectVar({
      id: 'var-secret',
      name: 'credential',
      type: 'node',
      value_type: 'secret' as VarInInspect['value_type'],
      value: 'temporary-debug-value',
      edited: true,
    })
    act(() =>
      result.current.appendNodeInspectVars(
        'node-1',
        [editedSecret],
        [createNode({ id: 'node-1', data: { type: BlockEnum.Code } })],
      ),
    )
    mockResetInspectorVar.mockRejectedValueOnce(
      new Error('This Secret variable cannot be restored to its last run value.'),
    )

    await act(async () => {
      await result.current.resetToLastRunVar('node-1', 'var-secret')
    })

    expect(store.getState().nodesWithInspectVars[0]?.vars).toEqual([editedSecret])
  })
})
