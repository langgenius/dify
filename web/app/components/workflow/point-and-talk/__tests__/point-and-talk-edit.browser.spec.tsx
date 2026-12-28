import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import { useStoreApi } from 'reactflow'
import { userEvent } from 'vite-plus/test/browser'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { CanvasNodesCatalogProbe } from '../../__tests__/canvas-nodes-catalog-probe'
import { createNode } from '../../__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import { BlockEnum } from '../../types'
import PointAndTalk from '../index'
import { fake, identifier } from './point-and-talk-api'
import 'reactflow/dist/style.css'

// spec: workflow-point-and-talk/edit-and-validate-a-private-draft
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
      <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    {
      historyStore: { nodes, edges: [] },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
    },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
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

// spec: workflow-point-and-talk/bind-variables-inside-a-prompt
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
        <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
      </div>,
      {
        historyStore: { nodes, edges: [] },
        resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
      },
    )
    await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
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

// spec: workflow-point-and-talk/install-a-missing-integration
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
        <PointAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
      </div>,
      { queryClient, historyStore: { nodes, edges: [] } },
    )
    await screen
      .getByRole('button', { name: 'workflow.pointAndTalk.hint' })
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

// spec: workflow-point-and-talk/add-loop-conversation-and-environment-variables
it('applies and persists added environment and conversation variables without leaking secrets', async () => {
  const nodes = [
    createNode({
      id: '1797650394812',
      data: { type: BlockEnum.Start, variables: [] },
    }),
    createNode({ id: '1797676429369', data: { type: BlockEnum.Answer, answer: '' } }),
  ]
  const existingSecret = {
    id: 'env-secret',
    name: 'API_SECRET',
    value_type: 'secret' as const,
    value: 'top-secret-value',
    description: '',
  }
  const generate = fake.console.apps.byAppId.workflowFragment.post
  const saveEnv = fake.console.apps.byAppId.workflows.draft.environmentVariables.post
  const saveConv = fake.console.apps.byAppId.workflows.draft.conversationVariables.post
  generate.mockImplementationOnce(async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      provider: 'plugin',
      model: 'demo',
      plan: {
        operations: [],
        changes: {
          nodes: [],
          links: [],
          removed: [],
          unlinked: [],
          placements: [],
          environment_variables: [
            {
              id: 'env-retries',
              name: 'RETRIES',
              value_type: 'number',
              value: 3,
              description: 'Retry count',
            },
          ],
          conversation_variables: [
            {
              id: 'conv-locale',
              name: 'locale',
              value_type: 'string',
              value: 'zh',
              description: '',
            },
          ],
        },
      },
    }
  })
  const close = vi.fn()
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultEdges={[]} />
      <CanvasNodesCatalogProbe />
      <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    {
      historyStore: { nodes, edges: [] },
      initialStoreState: {
        environmentVariables: [existingSecret],
        conversationVariables: [],
      },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'advanced-chat' },
    },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Add RETRIES env var and locale conversation var')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)

  const sentBody = generate.mock.calls[0]?.[0].body
  expect(JSON.stringify(sentBody)).not.toContain('top-secret-value')
  expect(sentBody?.environment_variables).toEqual([{ name: 'API_SECRET', value_type: 'secret' }])
  expect(sentBody?.draft?.environment_variables).toMatchObject([
    { id: 'env-secret', name: 'API_SECRET', value_type: 'secret' },
  ])
  expect(saveEnv).toHaveBeenCalledWith(
    expect.objectContaining({
      body: expect.objectContaining({
        patch: true,
        environment_variables: [
          {
            id: 'env-retries',
            name: 'RETRIES',
            value_type: 'number',
            value: 3,
            description: 'Retry count',
          },
        ],
      }),
    }),
  )
  expect(saveConv).toHaveBeenCalledWith(
    expect.objectContaining({
      body: {
        conversation_variables: [
          {
            id: 'conv-locale',
            name: 'locale',
            value_type: 'string',
            value: 'zh',
            description: '',
          },
        ],
      },
    }),
  )
  expect(screen.store.getState().environmentVariables).toHaveLength(2)
  expect(screen.store.getState().conversationVariables).toHaveLength(1)
})

const variableAndNodeFrame: FragmentStreamEventResponse = {
  event: 'result',
  provider: 'plugin',
  model: 'demo',
  plan: {
    operations: [],
    changes: {
      nodes: [{ id: 'server-id', data: { type: 'llm', title: 'Translate' } }],
      links: [],
      removed: [],
      unlinked: [],
      placements: [{ id: 'server-id' }],
      environment_variables: [
        { id: 'env-retries', name: 'RETRIES', value_type: 'number', value: 3, description: '' },
      ],
    },
  },
}

async function editWhileSavingVariable() {
  let finishSave = () => {}
  const saved = new Promise<void>((resolve) => {
    finishSave = resolve
  })
  const saveEnv = fake.console.apps.byAppId.workflows.draft.environmentVariables.post
  saveEnv.mockImplementationOnce(async () => {
    await saved
    return { result: 'success' }
  })
  fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(async function* () {
    yield variableAndNodeFrame
  })
  const nodes = [createNode({ id: 'start', data: { type: BlockEnum.Start, variables: [] } })]
  const close = vi.fn()
  let flow: ReturnType<typeof useStoreApi> | undefined
  function FlowProbe() {
    flow = useStoreApi()
    return null
  }
  const screen = await renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultEdges={[]} />
      <CanvasNodesCatalogProbe />
      <FlowProbe />
      <PointAndTalk voiceEnabled={false} appId={TEST_APP_ID} close={close} />
    </div>,
    {
      historyStore: { nodes, edges: [] },
      initialStoreState: { environmentVariables: [], conversationVariables: [] },
      resource: { kind: 'app', appId: TEST_APP_ID, mode: 'workflow' },
    },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
  await screen.getByRole('textbox').fill('Add RETRIES and translate')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.poll(() => saveEnv.mock.calls.length).toBe(1)
  const store = flow!
  const ids = () =>
    store
      .getState()
      .getNodes()
      .map((n) => n.id)
      .sort()
  return { screen, store, close, ids, finishSave }
}

// spec: workflow-point-and-talk/edit-and-validate-a-private-draft
it('keeps nodes added while variables are being saved', async () => {
  const { store, close, ids, finishSave } = await editWhileSavingVariable()
  const { getNodes, setNodes } = store.getState()
  setNodes([...getNodes(), createNode({ id: 'collaborator', data: { type: BlockEnum.Code } })])
  finishSave()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  expect(ids()).toEqual(['collaborator', 'server-id', 'start'])
})

// spec: workflow-point-and-talk/edit-and-validate-a-private-draft
it('does not change the graph when cancelled while variables are being saved', async () => {
  const { screen, close, ids, finishSave } = await editWhileSavingVariable()
  await userEvent.keyboard('{Escape}')
  expect(close).toHaveBeenCalledOnce()
  finishSave()
  await expect.poll(() => screen.store.getState().environmentVariables.length).toBe(1)
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(ids()).toEqual(['start'])
})
