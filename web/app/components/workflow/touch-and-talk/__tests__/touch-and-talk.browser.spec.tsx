import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactFlowInstance } from 'reactflow'
import { page } from 'vite-plus/test/browser'
import { paintedPixelCount } from '@/test/browser-media'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { setupFakeApi } from '@/test/fake-api'
import { CanvasNodesCatalogProbe } from '../../__tests__/canvas-nodes-catalog-probe'
import { createNode } from '../../__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import TouchAndTalk from '../index'
import 'reactflow/dist/style.css'

const microphone = vi.hoisted(() => ({ level: 0 }))
// boundary: device access and MP3 encoding are tested in the shared recorder suite.
vi.mock('@/app/components/base/voice-input/recorder', () => ({
  startVoiceRecorder: async () => ({
    analyser: {
      context: { sampleRate: 48000 },
      fftSize: 2048,
      frequencyBinCount: 1024,
      getByteFrequencyData: (bins: Uint8Array) => bins.fill(microphone.level),
    },
    stop: async () => new Blob(['audio']),
    cancel: async () => {},
  }),
}))

const identifier = 'vendor/tavily:1.0.0@digest'
const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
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
        <TouchAndTalk appId={TEST_APP_ID} close={close} />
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
      <TouchAndTalk appId={TEST_APP_ID} close={vi.fn()} />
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
      <TouchAndTalk appId={TEST_APP_ID} close={close} />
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
  await screen.getByRole('button', { name: 'workflow.touchAndTalk.repair' }).click()
  await expect.poll(() => close.mock.calls.length).toBe(1)
  expect(generate.mock.calls[2]?.[0].body).toMatchObject({
    instruction: 'Search',
    origin: { x: 100, y: 440 },
    apply_error: diagnostic,
    previous_turns: [{ instruction: 'Move it', clarification: 'Which node?' }],
  })
  await expect.poll(() => screen.store.temporal.getState().pastStates.length).toBe(1)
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
      <TouchAndTalk appId={TEST_APP_ID} close={vi.fn()} />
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
      <TouchAndTalk appId={TEST_APP_ID} close={close} />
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
      <TouchAndTalk appId={TEST_APP_ID} close={close} />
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
      <TouchAndTalk appId={TEST_APP_ID} close={close} />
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
        <TouchAndTalk appId={TEST_APP_ID} close={close} />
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
