import type { CommonNodeType } from '@/app/components/workflow/types'
import { act } from '@testing-library/react'
import { useStoreApi } from 'reactflow'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowCanvasHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum } from '@/app/components/workflow/types'
import useNodeCrud from '../use-node-crud'

type TestNodeData = CommonNodeType<{ value: string }>
const createData = (value = 'initial'): TestNodeData => ({
  type: BlockEnum.LLM,
  title: 'Test Node',
  desc: '',
  value,
})

it('saves edits to the current node after switching the editor to another node', () => {
  const { result, rerender } = renderWorkflowCanvasHook(
    ({ id, data }) => ({
      ...useNodeCrud(id, data),
      flow: useStoreApi(),
    }),
    {
      initialProps: { id: 'node-1', data: createData() },
      nodes: [
        createNode({ id: 'node-1', data: createData() }),
        createNode({ id: 'node-2', data: createData() }),
      ],
    },
  )

  act(() => result.current.setInputs(createData('changed')))
  expect(
    result.current.flow
      .getState()
      .getNodes()
      .map((node) => [node.id, node.data.value]),
  ).toEqual([
    ['node-1', 'changed'],
    ['node-2', 'initial'],
  ])

  rerender({ id: 'node-2', data: createData() })
  act(() => result.current.setInputs(createData('latest')))
  expect(
    result.current.flow
      .getState()
      .getNodes()
      .map((node) => [node.id, node.data.value]),
  ).toEqual([
    ['node-1', 'changed'],
    ['node-2', 'latest'],
  ])
})

it('removes omitted inputs but keeps runtime state and data the panel has not seen', () => {
  type OptionalData = CommonNodeType<{ value: string; filter?: string }>
  const seen: OptionalData = { ...createData(), filter: 'policy' }
  const { result } = renderWorkflowCanvasHook(
    ({ id, data }) => ({ ...useNodeCrud(id, data), flow: useStoreApi() }),
    {
      initialProps: { id: 'node-1', data: seen },
      nodes: [
        createNode({
          id: 'node-1',
          data: { ...seen, _runningStatus: 'running', addedElsewhere: true },
        }),
      ],
    },
  )
  const nodeData = () => result.current.flow.getState().getNodes()[0]!.data

  act(() => result.current.setInputs(createData('changed')))

  expect(nodeData()).not.toHaveProperty('filter')
  expect(nodeData()).toMatchObject({
    value: 'changed',
    _runningStatus: 'running',
    addedElsewhere: true,
  })
})

it('removes an input that an earlier edit added before the panel rendered again', () => {
  type OptionalData = CommonNodeType<{ value: string; filter?: string }>
  const { result } = renderWorkflowCanvasHook(
    ({ id, data }) => ({
      ...useNodeCrud<{ value: string; filter?: string }>(id, data),
      flow: useStoreApi(),
    }),
    {
      initialProps: { id: 'node-1', data: createData() as OptionalData },
      nodes: [createNode({ id: 'node-1', data: createData() })],
    },
  )

  act(() => {
    result.current.setInputs({ ...createData(), filter: 'policy' })
    result.current.setInputs(createData('changed'))
  })

  const [node] = result.current.flow.getState().getNodes()
  expect(node!.data).not.toHaveProperty('filter')
  expect(node!.data.value).toBe('changed')
})
