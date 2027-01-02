import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import { TEST_APP_ID } from '@/test/console/ids'
import { CanvasNodesCatalogProbe } from '../../__tests__/canvas-nodes-catalog-probe'
import { createEdge, createNode } from '../../__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import { BlockEnum } from '../../types'
import { getIterationStartNode, getLoopStartNode } from '../../utils/node-start'
import PointAndTalk from '../index'
import { fake } from './point-and-talk-api'
import 'reactflow/dist/style.css'

// spec: workflow-point-and-talk/ask-the-agent-to-repair-a-failed-edit
it('sends only the displayed diagnostic on explicit repair and commits the corrected edit once', async () => {
  const generate = fake.console.apps.byAppId.workflowFragment.post
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      model: 'demo',
      provider: 'plugin',
      plan: { operations: [], clarification: 'Which node?' },
    }
  })
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      model: 'demo',
      provider: 'plugin',
      plan: { operations: [{ kind: 'move', id: 'missing', config: { private: 'not exported' } }] },
    }
  })
  const close = vi.fn()
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} />
      <PointAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges: [] } },
  )
  await screen
    .getByRole('button', { name: 'workflow.pointAndTalk.hint' })
    .click({ position: { x: 100, y: 440 } })
  await screen.getByRole('textbox').fill('Move it')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText('Which node?')).toBeVisible()
  await screen.getByRole('textbox').fill('Search')
  await screen.getByRole('button', { name: 'common.operation.send' }).click()
  const error = screen.getByRole('alert')
  await expect.element(error).toHaveTextContent('move missing: Unknown node or alias: missing')
  const diagnostic = error.element().textContent
  expect(diagnostic).not.toContain('not exported')
  expect(generate).toHaveBeenCalledTimes(2)
  expect(screen.store.temporal.getState().pastStates).toHaveLength(0)
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      model: 'demo',
      provider: 'plugin',
      plan: { operations: [], clarification: 'Use the existing Search node?' },
    }
  })
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.repair' }).click()
  await expect.element(screen.getByText('Use the existing Search node?')).toBeVisible()
  await screen.getByRole('textbox').fill('Yes')
  await screen.getByRole('button', { name: 'common.operation.send' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  expect(generate.mock.calls[3]?.[0].body.apply_error).toBe(diagnostic)
  expect(generate.mock.calls[2]?.[0].body).toMatchObject({
    instruction: 'Search',
    origin: { x: 100, y: 440 },
    apply_error: diagnostic,
    previous_turns: [{ instruction: 'Move it', clarification: 'Which node?' }],
  })
  await expect.poll(() => screen.store.temporal.getState().pastStates.length).toBe(1)
})

// spec: workflow-point-and-talk/confirm-a-replacement-for-a-deleted-reply-source
it('previews a loop output before deleting the reply producer and reconnects on confirmation', async () => {
  const loop = '9149549a-8147-4abf-ba95-aac89430632e'
  const summary = '9dbff5a1-25bb-4aab-8d49-87fbaf9df402'
  const answer = '1797676429369'
  const nodes = [
    createNode({
      id: loop,
      data: {
        type: BlockEnum.Loop,
        title: 'Collect',
        loop_variables: [{ label: 'reports', var_type: 'array[string]' }],
      },
    }),
    createNode({
      id: summary,
      data: {
        type: BlockEnum.LLM,
        title: 'Summary',
        model: { mode: 'chat' },
        prompt_template: [{ text: `{{#${loop}.reports#}}` }],
      },
    }),
    createNode({
      id: answer,
      data: { type: BlockEnum.Answer, title: 'Reply', answer: `Result: {{#${summary}.text#}}` },
    }),
  ]
  const edges = [
    createEdge({ source: loop, target: summary }),
    createEdge({ source: summary, target: answer }),
  ]
  const generate = fake.console.apps.byAppId.workflowFragment.post
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      model: 'demo',
      provider: 'plugin',
      plan: { operations: [{ kind: 'delete', id: summary }] },
    }
  })
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultEdges={edges} />
      <CanvasNodesCatalogProbe />
      <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    {
      historyStore: { nodes, edges },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
    },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Delete Summary')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect
    .element(screen.getByText(/Summary.text → Collect.reports \(array\[string\]\)/))
    .toBeVisible()
  expect(screen.store.temporal.getState().pastStates).toHaveLength(0)
  await screen.getByRole('button', { name: 'common.operation.delete: Summary' }).click()
  await expect.poll(() => screen.store.temporal.getState().pastStates.length).toBe(1)
  const draft = screen.store.getState().workflowHistory
  expect(draft?.nodes.map((n) => n.id)).toEqual([loop, answer])
  expect(draft?.edges).toMatchObject([{ source: loop, target: answer }])
  expect(draft?.nodes[1]?.data).toMatchObject({ answer: `Result: {{#${loop}.reports#}}` })
  expect(generate).toHaveBeenCalledOnce()
})

// spec: workflow-point-and-talk/repair-a-branch-inside-a-loop
it('offers the missing branch instead of bypassing a decision and commits only on confirmation', async () => {
  const parentId = 'loop'
  const entry = getLoopStartNode(parentId)
  const nodes = [
    createNode({
      id: parentId,
      data: {
        type: BlockEnum.Loop,
        title: 'Research',
        start_node_id: entry.id,
        loop_variables: [{ label: 'reports', var_type: 'array[string]' }],
      },
    }),
    entry,
    createNode({
      id: 'decision',
      parentId,
      data: {
        type: BlockEnum.IfElse,
        title: 'Check',
        isInLoop: true,
        loop_id: parentId,
        _targetBranches: [
          { id: 'true', name: 'IF' },
          { id: 'false', name: 'ELSE' },
        ],
      },
    }),
    createNode({
      id: 'stop',
      parentId,
      data: { type: BlockEnum.LoopEnd, isInLoop: true, loop_id: parentId },
    }),
    createNode({
      id: 'collect',
      parentId,
      data: {
        type: BlockEnum.Assigner,
        isInLoop: true,
        loop_id: parentId,
        version: '2',
        items: [
          {
            operation: 'append',
            input_type: 'variable',
            value: ['tool', 'text'],
            variable_selector: [parentId, 'reports'],
          },
        ],
      },
    }),
    createNode({
      id: 'tool',
      data: { type: BlockEnum.Tool, title: 'Search', tool_parameters: {} },
    }),
    createNode({
      id: 'summary',
      data: {
        type: BlockEnum.LLM,
        title: 'Summary',
        model: { mode: 'chat' },
        prompt_template: [{ text: 'Read {{#tool.text#}}' }],
      },
    }),
  ]
  const edges = [
    createEdge({ source: entry.id, target: 'decision' }),
    createEdge({ source: 'decision', sourceHandle: 'false', target: 'stop' }),
    createEdge({ source: 'collect', target: 'stop' }),
    createEdge({ source: parentId, target: 'summary' }),
  ]
  const generate = fake.console.apps.byAppId.workflowFragment.post
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      model: 'demo',
      provider: 'plugin',
      plan: { operations: [{ kind: 'link', id: entry.id, target: 'tool', parent: parentId }] },
    }
  })
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultEdges={edges} />
      <CanvasNodesCatalogProbe />
      <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges } },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Collect search results inside the loop')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText(/Check \(true\) → Search → reports/)).toBeVisible()
  expect(screen.store.temporal.getState().pastStates).toHaveLength(0)
  await screen.getByRole('button', { name: 'common.operation.confirm' }).click()
  expect(close).toHaveBeenCalledOnce()
  expect(generate).toHaveBeenCalledOnce()
  await expect.poll(() => screen.store.temporal.getState().pastStates.length).toBe(1)
  const draft = screen.store.getState().workflowHistory
  expect(draft?.edges.slice(-2)).toMatchObject([
    { source: 'decision', sourceHandle: 'true', target: 'tool' },
    { source: 'tool', target: 'collect' },
  ])
  expect(draft?.nodes.find((n) => n.id === 'summary')?.data).toMatchObject({
    prompt_template: [{ text: 'Read {{#loop.reports#}}' }],
  })
})

// spec: workflow-point-and-talk/repair-a-container-entry-link
it('repairs an entry link using the existing node without replaying its creation', async () => {
  const entry = getIterationStartNode('group')
  const nodes = [
    createNode({ id: 'group', data: { type: BlockEnum.Iteration, start_node_id: entry.id } }),
    entry,
    createNode({ id: 'step', data: { type: BlockEnum.Code, variables: [] } }),
  ]
  const generate = fake.console.apps.byAppId.workflowFragment.post
  for (const parent of ['', 'group']) {
    generate.mockImplementationOnce(
      async function* (): AsyncGenerator<FragmentStreamEventResponse> {
        yield {
          event: 'result',
          model: 'demo',
          provider: 'plugin',
          plan: { operations: [{ kind: 'link', id: entry.id, target: 'step', parent }] },
        }
      },
    )
  }
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} />
      <CanvasNodesCatalogProbe />
      <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges: [] } },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Use step as the first child of group')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByRole('alert')).toBeVisible()
  expect(screen.getByRole('alert').element().textContent).toContain('parent=group')
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.repair' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  await expect.poll(() => screen.store.temporal.getState().pastStates.length).toBe(1)
  const draft = screen.store.getState().workflowHistory
  expect(draft?.nodes).toHaveLength(3)
  expect(draft?.nodes.find((node) => node.id === 'step')?.parentId).toBe('group')
  expect(draft?.edges).toMatchObject([{ source: entry.id, target: 'step' }])
})

// spec: workflow-point-and-talk/ask-the-agent-to-repair-a-failed-edit
it('includes earlier applied changes when the author sends a server validation error for repair', async () => {
  const generate = fake.console.apps.byAppId.workflowFragment.post
  const message = 'Operation 2 (update llm): unsupported config fields: wrong_field.'
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'plan',
      model: 'demo',
      provider: 'plugin',
      plan: { operations: [{ kind: 'move', id: 's', dx: 50 }] },
    }
    yield { event: 'error', repairable: true, message }
  })
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={[createNode({ id: 's' })]} />
      <PointAndTalk voiceEnabled appId={TEST_APP_ID} close={vi.fn()} />
    </div>,
  )
  await screen
    .getByRole('button', { name: 'workflow.pointAndTalk.hint' })
    .click({ position: { x: 100, y: 440 } })
  await screen.getByRole('textbox').fill('Move and rename')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByRole('alert')).toHaveTextContent(message)
  expect(generate).toHaveBeenCalledTimes(1)
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.repair' }).click()
  await expect
    .poll(() => generate.mock.calls[1]?.[0].body)
    .toMatchObject({
      apply_error: message,
      origin: { x: 100, y: 440 },
      nodes: [{ id: 's', position: { x: 150, y: 440 } }],
    })
})
