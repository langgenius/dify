import type { Shape } from '../../store/workflow'
import { act } from '@testing-library/react'
import { useReactFlow } from 'reactflow'
import { createEdge, createNode, createWorkflowRunningData } from '../../__tests__/fixtures'
import { renderWorkflowFlowHook } from '../../__tests__/workflow-test-env'
import { ControlMode } from '../../types'
import { useControlMode } from '../use-control-mode'
import { useWorkflowMoveMode } from '../use-workflow-panel-interactions'

const setup = (state: Partial<Shape> = {}) =>
  renderWorkflowFlowHook(
    () => ({
      mode: useWorkflowMoveMode(),
      controlMode: useControlMode(),
      flow: useReactFlow(),
    }),
    {
      nodes: [createNode({ id: 'a', data: { _isBundled: true } }), createNode({ id: 'b' })],
      edges: [createEdge({ source: 'a', target: 'b', data: { _isBundled: true } })],
      resource: { kind: 'app', appId: 'app-1', mode: 'workflow', collaborationEnabled: true },
      initialStoreState: state,
    },
  )

beforeEach(() => localStorage.clear())

it('blocks hand and pointer modes on a plain readonly canvas', () => {
  const { result } = setup({ canvasReadOnly: true })
  expect(result.current.mode.moveModeReadOnly).toBe(true)
  act(() => result.current.mode.handleModeHand())
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
})

it('allows hand and pointer modes while canvas editing is locked with interactive viewport', () => {
  const { result } = setup({
    canvasReadOnly: true,
    viewportInteractiveWhileReadOnly: true,
  })
  expect(result.current.mode.moveModeReadOnly).toBe(false)
  act(() => result.current.mode.handleModeHand())
  expect(result.current.controlMode).toBe(ControlMode.Hand)
  act(() => result.current.mode.handleModePointer())
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
})

it('switches from pointer to hand and clears the real graph selection', () => {
  const { result } = setup()
  act(() => result.current.mode.handleModeHand())
  expect(result.current.controlMode).toBe(ControlMode.Hand)
  expect(result.current.flow.getNode('a')?.data._isBundled).toBe(false)
  expect(result.current.flow.getEdges()[0]?.data._isBundled).toBe(false)
  act(() => result.current.mode.handleModePointer())
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
})

it('allows navigation and comments on a readonly canvas with interactive viewport', () => {
  const { result } = setup({
    canvasReadOnly: true,
    viewportInteractiveWhileReadOnly: true,
  })
  act(() => result.current.mode.handleModeHand())
  expect(result.current.controlMode).toBe(ControlMode.Hand)
  expect(result.current.flow.getNode('a')?.data._isBundled).toBe(false)
  act(() => result.current.mode.handleModeComment())
  expect(result.current.controlMode).toBe(ControlMode.Comment)
  expect(result.current.flow.getNode('a')?.data._isBundled).toBe(false)
  act(() => result.current.mode.handleModePointer())
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
})

it('preserves mode and graph selection while a workflow run blocks comments', () => {
  const { result } = setup({ workflowRunningData: createWorkflowRunningData() })
  act(() => result.current.mode.handleModeComment())
  expect(result.current.mode.canUseCommentMode).toBe(false)
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
  expect(result.current.flow.getNode('a')?.data._isBundled).toBe(true)
})

it('keeps the preferred mode across editors, and leaves comment mode behind', () => {
  const first = setup()
  act(() => first.result.current.mode.handleModeHand())
  act(() => first.result.current.mode.handleModeComment())
  expect(first.result.current.controlMode).toBe(ControlMode.Comment)
  first.unmount()

  const second = setup()
  expect(second.result.current.controlMode).toBe(ControlMode.Hand)
})

it('falls back to pointer mode when an earlier release stored comment mode', () => {
  localStorage.setItem('workflow-operation-mode', ControlMode.Comment)
  const { result } = setup()
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
})

it('uses hand mode while viewing a past run without changing the preferred mode', () => {
  const { result, store } = setup({ historyWorkflowData: { id: 'run-1', status: 'succeeded' } })
  expect(result.current.controlMode).toBe(ControlMode.Hand)
  act(() => store.setState({ historyWorkflowData: undefined }))
  expect(result.current.controlMode).toBe(ControlMode.Pointer)
})
