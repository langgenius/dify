import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactFlowInstance } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { startVoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { consoleQuery } from '@/service/console'
import { paintedPixelCount } from '@/test/browser-media'
import { TEST_APP_ID } from '@/test/console/ids'
import { createDefaultModelFixture } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { CanvasNodesCatalogProbe } from '../../__tests__/canvas-nodes-catalog-probe'
import { createEdge, createNode } from '../../__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import { BlockEnum } from '../../types'
import { getIterationStartNode, getLoopStartNode } from '../../utils/node-start'
import TouchAndTalk from '../index'
import 'reactflow/dist/style.css'

const microphone = vi.hoisted(() => ({ level: 0 }))
// boundary: device access and MP3 encoding are tested in the shared recorder suite.
vi.mock('@/app/components/base/voice-input/recorder', () => ({
  startVoiceRecorder: vi.fn(async () => ({
    analyser: {
      context: { sampleRate: 48000 },
      fftSize: 2048,
      frequencyBinCount: 1024,
      getByteFrequencyData: (bins: Uint8Array) => bins.fill(microphone.level),
    },
    stop: async () => new Blob(['audio']),
    cancel: async () => {},
  })),
}))

const identifier = 'vendor/tavily:1.0.0@digest'
const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        modelProviders: {
          byProvider: {
            models: {
              parameterRules: {
                get: () => ({
                  data: [
                    {
                      name: 'reasoning_effort',
                      type: 'string',
                      label: { en_US: 'Reasoning effort' },
                      options: ['low', 'high', 'max'],
                      default: 'high',
                    },
                  ],
                }),
              },
            },
          },
        },
        plugin: {
          install: { marketplace: { post: () => ({ all_installed: true, task_id: '' }) } },
        },
        tools: { builtin: { get: () => [] } },
      },
    },
    apps: {
      byAppId: {
        workflowDictation: {
          post: () => ({ text: 'move Search here' }),
        },
        workflowFragment: {
          async *post(): AsyncGenerator<FragmentStreamEventResponse> {
            yield {
              event: 'result',
              model: 'demo',
              provider: 'plugin',
              plan: { operations: [{ kind: 'move', id: 's' }] },
            }
          },
        },
      },
    },
  },
}))

// spec: workflow-touch-and-talk/edit-and-validate-a-private-draft
it('renders server changes once without replaying cumulative operations', async () => {
  const nodes = [
    createNode({
      id: '1797650394812',
      data: { type: BlockEnum.Start, variables: [{ variable: 'query' }] },
    }),
    createNode({ id: '1797676429369', data: { type: BlockEnum.Answer, answer: '' } }),
  ]
  const generate = fake.console.apps.byAppId.workflowFragment.post
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    const empty = { nodes: [], links: [], removed: [], unlinked: [], placements: [] }
    const operations: [] = []
    const base = { provider: 'plugin', model: 'demo' }
    yield {
      ...base,
      event: 'plan',
      plan: {
        operations,
        changes: {
          ...empty,
          nodes: [
            {
              id: 'server-id',
              data: {
                type: 'llm',
                title: 'Translate',
                model: { mode: 'chat' },
                prompt_template: [{ role: 'user', text: 'Translate' }],
              },
            },
          ],
          placements: [{ id: 'server-id' }],
          links: [{ source: '1797650394812', target: 'server-id' }],
        },
      },
    }
    yield {
      ...base,
      event: 'plan',
      plan: {
        operations,
        changes: {
          ...empty,
          nodes: [
            {
              id: '1797676429369',
              data: { type: 'answer', title: 'Reply', answer: '{{#server-id.text#}}' },
            },
          ],
          links: [{ source: 'server-id', target: '1797676429369' }],
        },
      },
    }
    yield { ...base, event: 'result', plan: { operations, changes: empty } }
  })
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultEdges={[]} />
      <CanvasNodesCatalogProbe />
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    {
      historyStore: { nodes, edges: [] },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
    },
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Create')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  await expect.poll(() => screen.store.getState().workflowHistory?.edges.length).toBe(2)
  const draft = screen.store.getState().workflowHistory!
  expect(draft.nodes.map((n) => n.id)).toEqual(['1797650394812', '1797676429369', 'server-id'])
  const last = draft.edges.find((e) => e.target === '1797676429369')!
  expect(draft.nodes.find((n) => n.id === last.target)?.data).toMatchObject({
    answer: `{{#${last.source}.text#}}`,
  })
  expect(generate.mock.calls[0]?.[0].body.draft?.nodes).toHaveLength(2)
})

// spec: workflow-touch-and-talk/bind-variables-inside-a-prompt
// Reduced from two model responses. Replay both cumulative frames against the Chatflow catalog.
it.each(['translate', 'iterate'])(
  'connects the existing reply in one generation: %s',
  async (scenario) => {
    const iterate = scenario === 'iterate'
    const nodes = [
      createNode({ id: 's', data: { type: BlockEnum.Start, variables: [{ variable: 'query' }] } }),
      createNode({ id: 'reply', data: { type: BlockEnum.Answer, answer: '' } }),
    ]
    const inputs = [{ name: 'query', source: 's', output: 'query' }]
    const link = (id: string, target: string) => ({ kind: 'link', id, target })
    const operations = iterate
      ? [
          {
            kind: 'code',
            id: 'split',
            inputs,
            code: 'def main(query):\n    return {"questions": query.splitlines()}',
            fields: [{ name: 'questions', type: 'array[string]' }],
          },
          {
            kind: 'node',
            id: 'it',
            node_type: 'iteration',
            config: { iterator_selector: ['split', 'questions'], output_selector: ['map', 'text'] },
          },
          {
            kind: 'llm',
            id: 'map',
            parent: 'it',
            prompt: 'Answer: {{item}}',
            inputs: [{ name: 'item', source: 'it', output: 'item' }],
          },
          {
            kind: 'llm',
            id: 'last',
            prompt: 'Summarize {{answers}}',
            inputs: [{ name: 'answers', source: 'it', output: 'output' }],
          },
          link('s', 'split'),
          link('split', 'it'),
          { ...link('it.start', 'map'), parent: 'it' },
          link('it', 'last'),
        ]
      : [{ kind: 'llm', id: 'last', prompt: 'Translate {{query}}', inputs }, link('s', 'last')]
    const plan = {
      operations: [
        ...operations,
        link('last', 'reply'),
        { kind: 'update', id: 'reply', node_type: 'answer', config: { answer: '{{#last.text#}}' } },
      ],
    }
    fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
      async function* (): AsyncGenerator<FragmentStreamEventResponse> {
        yield { event: 'plan', plan, model: 'demo', provider: 'plugin' }
        yield { event: 'result', plan, model: 'demo', provider: 'plugin' }
      },
    )
    const close = vi.fn()
    const screen = await renderWorkflowBrowserComponent(
      <div style={{ width: 900, height: 650, position: 'relative' }}>
        <WorkflowCanvas defaultNodes={nodes} defaultEdges={[]} />
        <CanvasNodesCatalogProbe />
        <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
      </div>,
      {
        historyStore: { nodes, edges: [] },
        resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
      },
    )
    await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click()
    await screen.getByRole('textbox').fill('Create')
    await screen
      .getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' })
      .click()
    await expect.poll(() => close.mock.calls.length).toBe(1)
    await expect
      .poll(() => screen.store.getState().workflowHistory?.edges.length)
      .toBe(iterate ? 5 : 2)
    const draft = screen.store.getState().workflowHistory!
    expect(draft.nodes).toHaveLength(iterate ? 7 : 3)
    const last = draft.edges.find((e) => e.target === 'reply')!
    expect(draft.nodes.find((n) => n.id === last.target)?.data).toMatchObject({
      answer: `{{#${last.source}.text#}}`,
    })
    const iteration = draft.nodes.find((n) => n.data.type === BlockEnum.Iteration)
    expect(draft.nodes.find((n) => n.id === last.source)?.data).toMatchObject({
      prompt_template: [
        { text: iterate ? `Summarize {{#${iteration?.id}.output#}}` : 'Translate {{#s.query#}}' },
      ],
    })
    expect(screen.store.temporal.getState().pastStates).toHaveLength(1)
  },
)

// spec: workflow-touch-and-talk/install-a-missing-integration
it.each(['install', 'dismiss'])(
  'commits the edit before offering installation and never replays it: %s',
  async (choice) => {
    const { queryClient } = createConsoleQueryWrapper({
      appDslVersion: '0.6.0',
      workspacePermissionKeys: ['plugin.install'],
      systemFeatures: { enable_marketplace: true },
    })
    const generate = fake.console.apps.byAppId.workflowFragment.post
    generate.mockImplementationOnce(
      async function* (): AsyncGenerator<FragmentStreamEventResponse> {
        yield {
          event: 'result',
          provider: 'plugin',
          model: 'demo',
          plan: {
            operations: [{ kind: 'move', id: 's' }],
            dependencies: [
              {
                plugin_id: 'vendor/tavily',
                identifier,
                provider: 'vendor/tavily/tavily',
                tools: [],
              },
            ],
          },
        }
      },
    )
    const workspace = fake.console.workspaces.current
    const install = workspace.plugin.install.marketplace.post
    const close = vi.fn()
    const nodes = [createNode({ id: 's' })]
    const screen = await renderWorkflowBrowserComponent(
      <div style={{ width: 900, height: 650, position: 'relative' }}>
        <WorkflowCanvas defaultNodes={nodes} />
        <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
      </div>,
      { queryClient, historyStore: { nodes, edges: [] } },
    )
    await screen
      .getByRole('button', { name: 'workflow.touchAndTalk.hint' })
      .click({ position: { x: 150, y: 400 } })
    await screen.getByRole('textbox').fill('install Tavily and move Search here')
    await screen
      .getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' })
      .click()
    await expect.element(screen.getByText('vendor/tavily · 1.0.0')).toBeVisible()
    await expect
      .poll(() => screen.store.getState().workflowHistory?.nodes[0]?.position)
      .toEqual({ x: 150, y: 400 })
    expect(install).not.toHaveBeenCalled()
    await screen
      .getByRole('button', {
        name: choice === 'install' ? 'plugin.installAction' : 'common.operation.cancel',
      })
      .click()
    await expect.poll(() => close.mock.calls.length).toBe(1)
    await expect
      .poll(() => install.mock.calls.map(([input]) => input.body.plugin_unique_identifiers))
      .toEqual(choice === 'install' ? [[identifier]] : [])
    expect(generate).toHaveBeenCalledOnce()
    expect(screen.store.getState().workflowHistory?.nodes[0]?.position).toEqual({ x: 150, y: 400 })
  },
)

// spec: workflow-touch-and-talk/follow-speech-and-processing-at-the-touch-point
it('reacts to microphone levels and contracts into a loader until the plan arrives', async () => {
  await page.viewport(1000, 750)
  const pending = createDeferred<{ text: string }>()
  fake.console.apps.byAppId.workflowDictation.post.mockReturnValueOnce(pending.promise)
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={[]} />
      <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={vi.fn()} />
    </div>,
  )
  const picker = screen.getByRole('button', { name: 'workflow.touchAndTalk.hint' })
  expect(getComputedStyle(picker.element()).cursor).toContain('data:image/svg+xml')
  const press = Promise.resolve(picker.click({ position: { x: 450, y: 360 }, delay: 1600 }))
  await expect.element(screen.getByText('common.voiceInput.speaking')).toBeVisible()
  const canvas = document.querySelector('canvas')!
  await expect.poll(() => paintedPixelCount(canvas)).toBeGreaterThan(0)
  const quiet = paintedPixelCount(canvas)
  microphone.level = 200
  await expect.poll(() => paintedPixelCount(canvas)).toBeGreaterThan(quiet * 2)
  expect(canvas.parentElement?.parentElement?.getBoundingClientRect().width).toBe(224)
  await press
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect
    .poll(() => canvas.parentElement?.parentElement?.getBoundingClientRect().width)
    .toBe(48)
  pending.resolve({ text: 'move Search here' })
  await expect.element(screen.getByText('move Search here')).toBeVisible()
  await expect
    .element(screen.getByRole('alert'))
    .toHaveTextContent('move s: Unknown node or alias: s')
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.stop' }).click()
  expect(fake.console.apps.byAppId.workflowFragment.post).toHaveBeenCalledOnce()
  expect(canvas.isConnected).toBe(false)
  microphone.level = 0
})

// spec: workflow-touch-and-talk/ask-the-agent-to-repair-a-failed-edit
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
      <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges: [] } },
  )
  await screen
    .getByRole('button', { name: 'workflow.touchAndTalk.hint' })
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
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.repair' }).click()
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

// spec: workflow-touch-and-talk/confirm-a-replacement-for-a-deleted-reply-source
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
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    {
      historyStore: { nodes, edges },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
    },
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click()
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

// spec: workflow-touch-and-talk/repair-a-branch-inside-a-loop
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
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges } },
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click()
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

// spec: workflow-touch-and-talk/repair-a-container-entry-link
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
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges: [] } },
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Use step as the first child of group')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByRole('alert')).toBeVisible()
  expect(screen.getByRole('alert').element().textContent).toContain('parent=group')
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.repair' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  await expect.poll(() => screen.store.temporal.getState().pastStates.length).toBe(1)
  const draft = screen.store.getState().workflowHistory
  expect(draft?.nodes).toHaveLength(3)
  expect(draft?.nodes.find((node) => node.id === 'step')?.parentId).toBe('group')
  expect(draft?.edges).toMatchObject([{ source: entry.id, target: 'step' }])
})

// spec: workflow-touch-and-talk/ask-the-agent-to-repair-a-failed-edit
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
      <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={vi.fn()} />
    </div>,
  )
  await screen
    .getByRole('button', { name: 'workflow.touchAndTalk.hint' })
    .click({ position: { x: 100, y: 440 } })
  await screen.getByRole('textbox').fill('Move and rename')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByRole('alert')).toHaveTextContent(message)
  expect(generate).toHaveBeenCalledTimes(1)
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.repair' }).click()
  await expect
    .poll(() => generate.mock.calls[1]?.[0].body)
    .toMatchObject({
      apply_error: message,
      origin: { x: 100, y: 440 },
      nodes: [{ id: 's', position: { x: 150, y: 440 } }],
    })
})

// spec: workflow-touch-and-talk/type-without-speech-recognition
it('keeps a long press and subsequent clarification text-only without a speech model', async () => {
  await page.viewport(1000, 750)
  vi.mocked(startVoiceRecorder).mockClear()
  fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
    async function* (): AsyncGenerator<FragmentStreamEventResponse> {
      yield {
        event: 'result',
        provider: 'plugin',
        model: 'demo',
        plan: { operations: [], clarification: 'Which node?' },
      }
    },
  )
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={[]} />
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={vi.fn()} />
    </div>,
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click({ delay: 400 })
  expect(startVoiceRecorder).not.toHaveBeenCalled()
  const input = screen.getByRole('textbox')
  await input.fill('Move it')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText('Which node?')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'common.voiceInput.start' }))
    .not.toBeInTheDocument()
  await input.fill('Search')
  await expect.element(screen.getByRole('button', { name: 'common.operation.send' })).toBeEnabled()
})

// spec: workflow-touch-and-talk/clarify-by-voice-or-text
it('keeps questions and replies separate and commits once after a typed and a spoken clarification', async () => {
  await page.viewport(1000, 750)
  const endpoints = fake.console.apps.byAppId
  const generate = endpoints.workflowFragment.post
  for (const clarification of ['Which node?', 'Where should it go?']) {
    generate.mockImplementationOnce(
      async function* (): AsyncGenerator<FragmentStreamEventResponse> {
        yield {
          event: 'result',
          provider: 'plugin',
          model: 'demo',
          plan: { operations: [], clarification },
        }
      },
    )
  }
  endpoints.workflowDictation.post.mockReturnValueOnce({ text: 'Here' })
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} />
      <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges: [] } },
  )
  await screen
    .getByRole('button', { name: 'workflow.touchAndTalk.hint' })
    .click({ position: { x: 100, y: 440 } })
  const input = screen.getByRole('textbox')
  await input.fill('Move it')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText('Which node?')).toBeVisible()
  await expect.element(screen.getByText('Move it')).toBeVisible()
  await expect.element(input).toHaveValue('')
  await input.fill('Search')
  await screen.getByRole('button', { name: 'common.operation.send' }).click()
  await expect.element(screen.getByText('Where should it go?')).toBeVisible()
  await expect.element(input).toHaveValue('')
  expect(screen.store.temporal.getState().pastStates).toHaveLength(0)
  await screen.getByRole('button', { name: 'common.voiceInput.start' }).click()
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  expect(generate.mock.calls[2]?.[0].body).toMatchObject({
    instruction: 'Here',
    origin: { x: 100, y: 440 },
    previous_turns: [
      { instruction: 'Move it', clarification: 'Which node?' },
      { instruction: 'Search', clarification: 'Where should it go?' },
    ],
  })
  await expect
    .poll(() => screen.store.getState().workflowHistory?.nodes[0]?.position)
    .toEqual({ x: 100, y: 440 })
  expect(screen.store.temporal.getState().pastStates).toHaveLength(1)
})

// spec: workflow-touch-and-talk/clarify-by-voice-or-text
it('discards a late voice reply when the author cancels clarification', async () => {
  await page.viewport(1000, 750)
  const endpoints = fake.console.apps.byAppId
  const pending = createDeferred<{ text: string }>()
  endpoints.workflowDictation.post.mockReturnValueOnce(pending.promise)
  endpoints.workflowFragment.post.mockImplementationOnce(
    async function* (): AsyncGenerator<FragmentStreamEventResponse> {
      yield {
        event: 'result',
        model: 'demo',
        provider: 'plugin',
        plan: { operations: [], clarification: 'Which node?' },
      }
    },
  )
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={[]} />
      <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
    </div>,
  )
  const picker = screen.getByRole('button', { name: 'workflow.touchAndTalk.hint' })
  const bounds = picker.element().getBoundingClientRect()
  await picker.click({ position: { x: 850, y: 600 } })
  await screen.getByRole('textbox').fill('Move it')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText('Which node?')).toBeVisible()
  const panel = screen.getByRole('textbox').element().closest('form')!
  await expect.poll(() => panel.getBoundingClientRect().width).toBe(panel.offsetWidth)
  const rect = panel.getBoundingClientRect()
  expect(rect.right).toBeLessThanOrEqual(bounds.right)
  expect(rect.bottom).toBeLessThanOrEqual(bounds.bottom)
  expect(rect.right).toBeGreaterThan(bounds.left + 850)
  expect(rect.bottom).toBeGreaterThan(bounds.top + 600)
  await screen.getByRole('button', { name: 'common.voiceInput.start' }).click()
  await screen.getByRole('button', { name: 'common.voiceInput.stop' }).click()
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect.poll(() => panel.getBoundingClientRect().width).toBeLessThan(48)
  const dot = document
    .querySelector('[data-loading="true"] canvas')!
    .parentElement!.parentElement!.getBoundingClientRect()
  expect(dot.left + dot.width / 2).toBeCloseTo(bounds.left + 850)
  expect(dot.top + dot.height / 2).toBeCloseTo(bounds.top + 600)
  await screen.getByRole('button', { name: 'common.operation.cancel' }).click()
  pending.resolve({ text: 'Search' })
  await pending.promise
  expect(close).toHaveBeenCalledOnce()
  expect(endpoints.workflowFragment.post).toHaveBeenCalledOnce()
  expect(screen.store.temporal.getState().pastStates).toHaveLength(0)
})

// spec: workflow-touch-and-talk/edit-existing-nodes
it('moves the node automatically at the zoom-adjusted point after dictation', async () => {
  await page.viewport(1000, 750)
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultViewport={{ x: 20, y: 10, zoom: 2 }} />
      <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
    </div>,
    { historyStore: { nodes, edges: [] } },
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.hint' }).click({
    position: { x: 700, y: 510 },
    delay: 400,
  })
  await expect.poll(() => close.mock.calls.length).toBe(1)
  await expect.element(screen.getByRole('textbox')).not.toBeInTheDocument()
  const endpoints = fake.console.apps.byAppId
  expect(endpoints.workflowDictation.post.mock.calls[0]?.[0].body.file.type).toBe('audio/mp3')
  expect(endpoints.workflowFragment.post.mock.calls[0]?.[0].body).toMatchObject({
    instruction: 'move Search here',
    origin: { x: 340, y: 250 },
    nodes: [{ id: 's', position: { x: 0, y: 0 } }],
  })
  await expect
    .poll(() => screen.store.getState().workflowHistory?.nodes[0]?.position)
    .toEqual({ x: 340, y: 250 })
  expect(screen.store.temporal.getState().pastStates).toHaveLength(1)
})

// spec: workflow-touch-and-talk/complete-a-simple-chain-in-one-response
it('offers supported reasoning settings and sends the selection only for the edit', async () => {
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  const nodes = [createNode({ id: 's' })]
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} />
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={vi.fn()} />
    </div>,
    { queryClient, historyStore: { nodes, edges: [] } },
  )
  queryClient.setQueryData(
    consoleQuery.workspaces.current.defaultModel.get.queryKey({
      input: { query: { model_type: 'llm' } },
    }),
    { data: createDefaultModelFixture() },
  )
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.textHint' }).click()
  const effort = screen.getByRole('combobox', { name: 'Reasoning effort' })
  await expect.element(effort.getByText('low')).toBeVisible()
  await effort.click()
  await page.getByRole('option', { name: 'high' }).click()
  await screen.getByRole('textbox').fill('Move Search here')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect
    .poll(
      () =>
        fake.console.apps.byAppId.workflowFragment.post.mock.calls[0]?.[0].body.reasoning_effort,
    )
    .toBe('high')
  window.localStorage.removeItem('dify-touch-and-talk-reasoning-effort')
})

// spec: workflow-touch-and-talk/inspect-generation-activity
it('shows measured output and recent calls without obstructing cancellation at the canvas edge', async () => {
  await page.viewport(1000, 750)
  const tools = createDeferred<void>()
  const pending = createDeferred<void>()
  fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
    async function* (): AsyncGenerator<FragmentStreamEventResponse> {
      yield { event: 'generation_progress', updates: 6, tokens_per_second: 42 }
      await tools.promise
      yield { event: 'outline', steps: ['start', 'llm', 'end'] }
      yield { event: 'generation_progress', updates: 12, tokens_per_second: null }
      for (const [sequence, tool] of [
        'list_files',
        'read_file',
        'search_tools',
        'list_models',
      ].entries()) {
        yield { event: 'tool_started', sequence, tool }
        if (sequence < 3)
          yield { event: 'tool_finished', sequence, elapsed_ms: 80 + sequence, success: true }
      }
      await pending.promise
    },
  )
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={[]} />
      <TouchAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
  )
  await screen
    .getByRole('button', { name: 'workflow.touchAndTalk.textHint' })
    .click({ position: { x: 885, y: 640 } })
  await screen.getByRole('textbox').fill('Add search')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  const activity = screen.getByRole('button', { name: 'workflow.touchAndTalk.activity' })
  await expect.element(activity).toHaveTextContent('42 tokens/s')
  const cancel = screen.getByRole('button', { name: 'common.operation.cancel' })
  expect(activity.element().getBoundingClientRect().bottom).toBeLessThan(
    cancel.element().getBoundingClientRect().top,
  )
  tools.resolve()
  await expect
    .element(
      activity.getByText('workflow.blocks.start → workflow.blocks.llm → workflow.blocks.end'),
    )
    .toBeVisible()
  expect(activity.element().textContent).toContain('list_models')
  await activity.hover()
  const details = page.getByRole('dialog', { name: 'workflow.touchAndTalk.activity' })
  await expect.element(details.getByText('82 ms')).toBeVisible()
  await expect.element(details.getByText('workflow.common.running')).toBeVisible()
  await expect.element(details.getByText('list_files')).not.toBeInTheDocument()
  await expect.element(details).not.toHaveTextContent('tokens/s')
  await cancel.click()
  pending.resolve()
  expect(close).toHaveBeenCalledOnce()
})

// spec: workflow-touch-and-talk/follow-speech-and-processing-at-the-touch-point
// spec: workflow-touch-and-talk/follow-new-nodes-and-connections
// spec: workflow-touch-and-talk/stream-edits-before-completion
it.each(['cancel', 'disconnect', 'complete'])(
  'writes real nodes and connections before completion and keeps them on %s',
  async (reason) => {
    await page.viewport(1000, 750)
    const nextOperation = createDeferred<void>()
    const pending = createDeferred<void>()
    const operations = [
      { kind: 'llm', id: 'a', title: 'First' },
      {
        kind: 'llm',
        id: 'b',
        title: 'Second',
        inputs: [{ name: 'source', source: 'a', output: 'text' }],
      },
      { kind: 'link', id: 'a', target: 'b' },
    ]
    fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
      async function* (): AsyncGenerator<FragmentStreamEventResponse> {
        yield {
          event: 'plan',
          model: 'demo',
          provider: 'plugin',
          plan: { operations: operations.slice(0, 1) },
        }
        await nextOperation.promise
        yield {
          event: 'plan',
          model: 'demo',
          provider: 'plugin',
          plan: { operations: operations.slice(0, 2) },
        }
        yield { event: 'plan', model: 'demo', provider: 'plugin', plan: { operations } }
        await pending.promise
        if (reason !== 'disconnect')
          yield {
            event: 'result',
            model: 'demo',
            provider: 'plugin',
            plan: { operations },
          }
      },
    )
    const close = vi.fn()
    let flow: ReactFlowInstance | undefined
    const initial = { x: 20, y: 10, zoom: 2 }
    const screen = await renderWorkflowBrowserComponent(
      <div style={{ width: 900, height: 650, position: 'relative' }}>
        <WorkflowCanvas
          defaultNodes={[]}
          defaultViewport={initial}
          onInit={(instance) => {
            flow = instance
          }}
        />
        <CanvasNodesCatalogProbe />
        <TouchAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
      </div>,
      { initialStoreState: { rightPanelWidth: 200 } },
    )
    await screen.getByRole('button', { name: 'workflow.touchAndTalk.hint' }).click({
      position: { x: 100, y: 440 },
    })
    await screen.getByRole('textbox').fill('Connect two models')
    await screen
      .getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' })
      .click()
    const titles = () => flow?.getNodes().map((n) => n.data.title)
    await expect.poll(titles).toEqual(['First'])
    const first = flow!.getNodes()[0]!.id
    // Center the node, then the gap between its output and the next node's input.
    await expect.poll(() => flow?.getViewport()).toEqual({ x: 30, y: -153, zoom: 2 })
    const cancel = screen.getByRole('button', { name: 'common.operation.cancel' })
    const circle = cancel.element()
    expect(circle.closest('[data-loading="true"]')).toBeTruthy()
    expect(circle.getBoundingClientRect().width).toBe(48)
    nextOperation.resolve()
    await expect.poll(titles).toEqual(['First', 'Second'])
    const second = flow!.getNodes()[1]!
    expect(flow!.getEdges()).toMatchObject([{ source: first, target: second.id }])
    expect(second.data.prompt_template[0].text).toContain(`{{#${first}.text#}}`)
    const source = flow!.getNodes()[0]!
    const midpoint = (source.position.x + (source.width || 240) + second.position.x) / 2
    const edgeViewport = { x: 350 - midpoint * 2, y: -153, zoom: 2 }
    await expect.poll(() => flow?.getViewport()).toEqual(edgeViewport)
    expect(cancel.element()).toBe(circle)
    await cancel.hover()
    expect(getComputedStyle(circle.querySelector('.i-ri-close-line')!).display).not.toBe('none')
    expect(getComputedStyle(circle.querySelector('.i-ri-sparkling-2-fill')!).display).toBe('none')
    if (reason === 'cancel') await cancel.click()
    pending.resolve()
    await expect
      .poll(() => flow?.getViewport())
      .toEqual(reason === 'complete' ? edgeViewport : initial)
    await expect.poll(() => close.mock.calls.length).toBe(reason === 'disconnect' ? 0 : 1)
    expect(titles()).toEqual(['First', 'Second'])
    expect(flow!.getEdges()).toHaveLength(1)
    expect(screen.getByRole('alert').all()).toHaveLength(reason === 'disconnect' ? 1 : 0)
    expect(fake.console.apps.byAppId.workflowDictation.post).not.toHaveBeenCalled()
    await expect.poll(() => screen.store.getState().workflowHistory?.edges.length).toBe(1)
  },
)
