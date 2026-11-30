import type { EditorResource } from '@/app/components/workflow/editor-resource/resource'
import { act } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { lastRunQueryKey } from '@/service/workflow-queries'
import { createExternalAgentAsset } from '@/test/console/external-agents'
import { createTestQueryClient } from '@/test/query-client'
import { createExternalAgentWorkflowPreviewData } from '../defaults'
import { useExternalAgentSingleRunCompletion } from '../use-single-run-completion'

it('reconciles an external node that finished while its panel was closed once on reopen', () => {
  const resource: EditorResource = {
    kind: 'app',
    appId: 'app-1',
    mode: 'workflow',
    collaborationEnabled: false,
  }
  const external = createExternalAgentAsset()
  const node = createNode({
    id: 'external',
    data: {
      ...createExternalAgentWorkflowPreviewData(external),
      type: BlockEnum.AgentV2,
      _externalSingleRunExecutionId: 'execution-1',
      _singleRunningStatus: NodeRunningStatus.Paused,
    },
  })
  const queryClient = createTestQueryClient()
  onTestFinished(() => queryClient.clear())
  const key = lastRunQueryKey(resource, node.id)
  const execution = {
    id: 'execution-1',
    status: 'succeeded',
    process_data: { external_invocation_id: 'invocation-1' },
  }
  queryClient.setQueryData(key, execution)
  const onCompleted = vi.fn(async () => {})
  const { result, rerender } = renderWorkflowFlowHook(
    () => {
      useExternalAgentSingleRunCompletion({
        resource,
        nodeId: node.id,
        executionId: 'execution-1',
        onCompleted,
      })
      return useStoreApi()
    },
    { resource, queryClient, nodes: [node] },
  )
  expect(result.current.getState().getNodes()[0]?.data).toMatchObject({
    _externalSingleRunExecutionId: undefined,
    _singleRunningStatus: NodeRunningStatus.Succeeded,
  })
  rerender()
  act(() => queryClient.setQueryData(key, { ...execution, title: 'Completed Agent' }))
  expect(onCompleted).toHaveBeenCalledExactlyOnceWith(execution)
})
