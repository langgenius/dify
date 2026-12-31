import type { WorkflowTranslate } from '@/app/components/workflow/run/utils/format-log/parallel'
import { act, waitFor } from '@testing-library/react'
import { mergeExternalRunTracing } from '@/app/components/workflow-app/hooks/external-run-tracing'
import formatNodeList from '@/app/components/workflow/run/utils/format-log'
import { getIterationResultList } from '@/app/components/workflow/run/utils/format-log/iteration'
import { withSelectorKey } from '@/test/i18n-mock'
import {
  createEdge,
  createMultiRoundTrace,
  createNode,
  createNodeTracing,
} from '../../../__tests__/fixtures'
import { baseRunningData } from '../../../__tests__/workflow-test-env'
import { ErrorHandleTypeEnum } from '../../../nodes/_base/components/error-handle/types'
import { HUMAN_INPUT_TIMEOUT_HANDLE } from '../../../nodes/human-input/shared/constants'
import { BlockEnum, NodeRunningStatus } from '../../../types'
import { useWorkflowNodeFinished } from '../use-workflow-node-finished'
import { useWorkflowNodeIterationFinished } from '../use-workflow-node-iteration-finished'
import { useWorkflowNodeIterationStarted } from '../use-workflow-node-iteration-started'
import { useWorkflowNodeLoopFinished } from '../use-workflow-node-loop-finished'
import { useWorkflowNodeLoopStarted } from '../use-workflow-node-loop-started'
import { useWorkflowNodeStarted } from '../use-workflow-node-started'
import {
  containerParams,
  createNodeFinishedResponse,
  createNodeStartedResponse,
  getEdgeRuntimeState,
  getNodeRuntimeState,
  renderViewportHook,
} from './test-helpers'

describe('useWorkflowNodeStarted', () => {
  it.each([
    ['1', NodeRunningStatus.Succeeded, { __action_id: '' }, [HUMAN_INPUT_TIMEOUT_HANDLE]],
    ['2', NodeRunningStatus.Succeeded, { __action_id: '' }, [HUMAN_INPUT_TIMEOUT_HANDLE]],
    ['2', NodeRunningStatus.Succeeded, { __action_id: 'approve' }, ['approve']],
    ['1', NodeRunningStatus.Succeeded, {}, []],
    ['1', NodeRunningStatus.Failed, { __action_id: '' }, []],
    ['1', NodeRunningStatus.Exception, { __action_id: '' }, [ErrorHandleTypeEnum.failBranch]],
  ] as const)(
    'highlights only the selected Human Input v%s edge after %s with outputs %j',
    (version, status, outputs, expectedHandles) => {
      const input = createNodeTracing({ node_id: 'input', node_type: BlockEnum.HumanInput })
      const { result } = renderViewportHook(
        () => ({ ...useWorkflowNodeStarted(), ...useWorkflowNodeFinished() }),
        {
          nodes: [
            createNode({ id: 'input', data: { type: BlockEnum.HumanInput, version } }),
            createNode({ id: 'n1' }),
          ],
          edges: [HUMAN_INPUT_TIMEOUT_HANDLE, 'approve', ErrorHandleTypeEnum.failBranch].map(
            (sourceHandle) => createEdge({ source: 'input', target: 'n1', sourceHandle }),
          ),
          initialStoreState: {
            workflowRunningData: baseRunningData({ tracing: [input] }),
            autoFollowExecution: false,
          },
        },
      )

      act(() => {
        result.current.handleWorkflowNodeFinished(
          createNodeFinishedResponse({
            data: {
              ...input,
              status,
              outputs,
              execution_metadata:
                status === NodeRunningStatus.Exception
                  ? { error_strategy: ErrorHandleTypeEnum.failBranch }
                  : undefined,
            },
          }),
        )
        result.current.handleWorkflowNodeStarted(createNodeStartedResponse(), containerParams)
      })

      const downstream = result.current.nodes.find((node) => node.id === 'n1')
      expect(getNodeRuntimeState(downstream)._runningStatus).toBe(NodeRunningStatus.Running)
      const activeEdges = result.current.edges.filter(
        (edge) => getEdgeRuntimeState(edge)._targetRunningStatus === NodeRunningStatus.Running,
      )
      expect(activeEdges.map((edge) => edge.sourceHandle)).toEqual(expectedHandles)
      for (const edge of activeEdges)
        expect(getEdgeRuntimeState(edge)._sourceRunningStatus).toBe(status)
    },
  )

  it('keeps one completed trace with execution data when the first node is replayed', () => {
    const { result, store } = renderViewportHook(
      () => ({ ...useWorkflowNodeStarted(), ...useWorkflowNodeFinished() }),
      { initialStoreState: { workflowRunningData: baseRunningData() } },
    )
    const started = createNodeStartedResponse()
    started.data = {
      ...started.data,
      id: 'trace-1',
      index: 1,
      title: 'Request',
      inputs: { request: 'Review this request' },
      extras: { icon: { content: '👤', background: '#ffffff' } },
    }
    const finished = createNodeFinishedResponse({
      data: {
        ...started.data,
        status: NodeRunningStatus.Succeeded,
        process_data: { decision: 'approve' },
        outputs: { text: 'Approved' },
      },
    })
    delete finished.data.extras

    for (const event of [started, { ...started, data: { ...started.data, extras: {} } }]) {
      act(() => {
        result.current.handleWorkflowNodeStarted(event, containerParams)
        result.current.handleWorkflowNodeFinished(finished)
      })
    }

    expect(store.getState().workflowRunningData!.tracing).toEqual([
      { ...finished.data, extras: started.data.extras },
    ])
  })

  it.each([
    { autoFollowExecution: true, x: 200, y: 310 },
    { autoFollowExecution: false, x: 0, y: 0 },
  ])(
    'pushes to tracing, sets node running, and adjusts viewport for root node: %j',
    async ({ autoFollowExecution, x, y }) => {
      const { result, store } = renderViewportHook(() => useWorkflowNodeStarted(), {
        initialStoreState: {
          workflowRunningData: baseRunningData(),
          autoFollowExecution,
        },
      })

      act(() => {
        result.current.handleWorkflowNodeStarted(createNodeStartedResponse(), containerParams)
      })

      const tracing = store.getState().workflowRunningData!.tracing!
      expect(tracing).toHaveLength(1)
      expect(tracing[0]!.status).toBe(NodeRunningStatus.Running)

      await waitFor(() => {
        const transform = result.current.reactFlowStore.getState().transform
        expect(transform[0]).toBe(x)
        expect(transform[1]).toBe(y)
        expect(transform[2]).toBe(1)

        const node = result.current.nodes.find((item) => item.id === 'n1')
        expect(getNodeRuntimeState(node)._runningStatus).toBe(NodeRunningStatus.Running)
        expect(getNodeRuntimeState(node)._waitingRun).toBe(false)
        expect(getEdgeRuntimeState(result.current.edges[0])._targetRunningStatus).toBe(
          NodeRunningStatus.Running,
        )
      })
    },
  )

  it('does not adjust viewport for child nodes', async () => {
    const { result } = renderViewportHook(() => useWorkflowNodeStarted(), {
      initialStoreState: { workflowRunningData: baseRunningData() },
    })

    act(() => {
      result.current.handleWorkflowNodeStarted(
        createNodeStartedResponse({
          data: { node_id: 'n2' } as never,
        }),
        containerParams,
      )
    })

    await waitFor(() => {
      const transform = result.current.reactFlowStore.getState().transform
      expect(transform[0]).toBe(0)
      expect(transform[1]).toBe(0)
      expect(transform[2]).toBe(1)
      expect(
        getNodeRuntimeState(result.current.nodes.find((item) => item.id === 'n2'))._runningStatus,
      ).toBe(NodeRunningStatus.Running)
    })
  })

  it('updates existing tracing entry when the same execution is started again', () => {
    const { result, store } = renderViewportHook(() => useWorkflowNodeStarted(), {
      initialStoreState: {
        workflowRunningData: baseRunningData({
          tracing: [
            createNodeTracing({ node_id: 'n0', status: NodeRunningStatus.Succeeded }),
            createNodeTracing({ node_id: 'n1', status: NodeRunningStatus.Succeeded }),
          ],
        }),
      },
    })

    act(() => {
      result.current.handleWorkflowNodeStarted(
        createNodeStartedResponse({ data: createNodeTracing({ node_id: 'n1' }) }),
        containerParams,
      )
    })

    const tracing = store.getState().workflowRunningData!.tracing!
    expect(tracing).toHaveLength(2)
    expect(tracing[0]).toMatchObject({ node_id: 'n0', status: NodeRunningStatus.Succeeded })
    expect(tracing[1]).toMatchObject({ node_id: 'n1', status: NodeRunningStatus.Running })
  })

  it.each([BlockEnum.Iteration, BlockEnum.Loop])(
    'updates the persisted %s trace when live events resume after an external wait',
    (kind) => {
      const persisted = {
        id: 'container-execution',
        node_id: 'n1',
        node_type: kind,
        status: NodeRunningStatus.Running,
      }
      const { result, store } = renderViewportHook(
        () => ({
          ...useWorkflowNodeStarted(),
          ...useWorkflowNodeIterationStarted(),
          ...useWorkflowNodeIterationFinished(),
          ...useWorkflowNodeLoopStarted(),
          ...useWorkflowNodeLoopFinished(),
        }),
        {
          initialStoreState: {
            workflowRunningData: baseRunningData({
              tracing: mergeExternalRunTracing(undefined, [persisted]),
            }),
          },
        },
      )
      const isIteration = kind === BlockEnum.Iteration
      const start = isIteration
        ? result.current.handleWorkflowNodeIterationStarted
        : result.current.handleWorkflowNodeLoopStarted
      const finish = isIteration
        ? result.current.handleWorkflowNodeIterationFinished
        : result.current.handleWorkflowNodeLoopFinished
      const resumed = createNodeTracing(persisted)
      const containerEventData = { ...resumed, id: persisted.node_id }
      const completed = {
        ...containerEventData,
        status: NodeRunningStatus.Succeeded,
        outputs: { result: [1, 2] },
        execution_metadata: isIteration
          ? { iteration_duration_map: { '0': 0.1, '1': 0.2 } }
          : { loop_duration_map: { '0': 0.1, '1': 0.2 } },
      }

      act(() => {
        result.current.handleWorkflowNodeStarted(
          createNodeStartedResponse({ data: resumed }),
          containerParams,
        )
        start(createNodeStartedResponse({ data: containerEventData }), containerParams)
      })

      expect(store.getState().workflowRunningData!.tracing).toMatchObject([persisted])

      act(() => {
        finish(createNodeFinishedResponse({ data: completed }))
      })

      expect(store.getState().workflowRunningData!.tracing).toMatchObject([
        { ...completed, id: persisted.id },
      ])
    },
  )

  it.each(['iteration', 'parallel iteration', 'loop'] as const)(
    'keeps the input for each %s round in the live trace',
    (mode) => {
      const { container, events } = createMultiRoundTrace(mode)
      const { result, store } = renderViewportHook(
        () => ({ ...useWorkflowNodeStarted(), ...useWorkflowNodeFinished() }),
        { initialStoreState: { workflowRunningData: baseRunningData({ tracing: [container] }) } },
      )

      act(() => {
        for (const { type, data } of events) {
          if (type === 'started')
            result.current.handleWorkflowNodeStarted(
              createNodeStartedResponse({ data }),
              containerParams,
            )
          else result.current.handleWorkflowNodeFinished(createNodeFinishedResponse({ data }))
        }
      })

      const traces = store.getState().workflowRunningData!.tracing!
      const t = withSelectorKey((key: string) => key, 'workflow') as WorkflowTranslate
      const [formatted] = formatNodeList(traces, t)
      const rounds =
        mode === 'loop' ? formatted!.details : getIterationResultList(formatted!, traces)
      expect(rounds?.map(([node]) => node?.inputs.arg1)).toEqual([1, 2, 3])
    },
  )
})
