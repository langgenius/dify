import type { WorkflowTranslate } from '@/app/components/workflow/run/utils/format-log/parallel'
import { act, waitFor } from '@testing-library/react'
import formatNodeList from '@/app/components/workflow/run/utils/format-log'
import { withSelectorKey } from '@/test/i18n-mock'
import { createMultiRoundTrace, createNodeTracing } from '../../../__tests__/fixtures'
import { baseRunningData } from '../../../__tests__/workflow-test-env'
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
  it('pushes to tracing, sets node running, and adjusts viewport for root node', async () => {
    const { result, store } = renderViewportHook(() => useWorkflowNodeStarted(), {
      initialStoreState: { workflowRunningData: baseRunningData() },
    })

    act(() => {
      result.current.handleWorkflowNodeStarted(createNodeStartedResponse(), containerParams)
    })

    const tracing = store.getState().workflowRunningData!.tracing!
    expect(tracing).toHaveLength(1)
    expect(tracing[0]!.status).toBe(NodeRunningStatus.Running)

    await waitFor(() => {
      const transform = result.current.reactFlowStore.getState().transform
      expect(transform[0]).toBe(200)
      expect(transform[1]).toBe(310)
      expect(transform[2]).toBe(1)

      const node = result.current.nodes.find((item) => item.id === 'n1')
      expect(getNodeRuntimeState(node)._runningStatus).toBe(NodeRunningStatus.Running)
      expect(getNodeRuntimeState(node)._waitingRun).toBe(false)
      expect(getEdgeRuntimeState(result.current.edges[0])._targetRunningStatus).toBe(
        NodeRunningStatus.Running,
      )
    })
  })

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
    expect(tracing[1]!.status).toBe(NodeRunningStatus.Running)
  })

  it.each([BlockEnum.Iteration, BlockEnum.Loop])(
    'updates the persisted %s trace when live events resume',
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
              tracing: [createNodeTracing(persisted)],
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
      const rounds = formatted!.details
      expect(rounds?.map(([node]) => node?.inputs.arg1)).toEqual([1, 2, 3])
    },
  )
})
