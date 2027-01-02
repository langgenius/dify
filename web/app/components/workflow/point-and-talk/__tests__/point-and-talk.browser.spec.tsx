import type { FragmentStreamEventResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactFlowInstance } from 'reactflow'
import type { Locator } from 'vite-plus/test/browser'
import { page, userEvent } from 'vite-plus/test/browser'
import { startVoiceRecorder } from '@/app/components/base/voice-input/recorder'
import { consoleQuery } from '@/service/console'
import { paintedPixelCount } from '@/test/browser-media'
import { TEST_APP_ID } from '@/test/console/ids'
import { createDefaultModelFixture } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { CanvasNodesCatalogProbe } from '../../__tests__/canvas-nodes-catalog-probe'
import { createNode } from '../../__tests__/fixtures'
import { renderWorkflowBrowserComponent } from '../../__tests__/workflow-browser-test-env'
import { WorkflowCanvas } from '../../shortcuts/workflow-canvas'
import PointAndTalk from '../index'
import { fake } from './point-and-talk-api'
import 'reactflow/dist/style.css'

function useTimers(withIntervals = false) {
  vi.useFakeTimers({
    shouldAdvanceTime: true,
    toFake: withIntervals
      ? ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date']
      : ['setTimeout', 'clearTimeout', 'Date'],
  })
  onTestFinished(() => {
    vi.useRealTimers()
  })
}

async function holdPointer(
  target: Locator,
  ms: number,
  position?: { x: number; y: number },
  during?: () => Promise<void>,
) {
  const bounds = target.element().getBoundingClientRect()
  const coords = position
    ? { x: bounds.left + position.x, y: bounds.top + position.y }
    : { x: bounds.left + bounds.width / 2, y: bounds.top + bounds.height / 2 }
  await userEvent.pointer({ coords, keys: '[MouseLeft>]' })
  try {
    await vi.advanceTimersByTimeAsync(ms)
    await during?.()
  } finally {
    await userEvent.pointer('[/MouseLeft]')
  }
}

function clarificationStream(clarification: string) {
  return async function* (): AsyncGenerator<FragmentStreamEventResponse> {
    yield {
      event: 'result',
      provider: 'plugin',
      model: 'demo',
      plan: { operations: [], clarification },
    }
  }
}

function renderStage(
  {
    nodes = [],
    voiceEnabled = true,
    close = vi.fn(),
    defaultViewport,
  }: {
    nodes?: ReturnType<typeof createNode>[]
    voiceEnabled?: boolean
    close?: () => void
    defaultViewport?: { x: number; y: number; zoom: number }
  } = {},
  options?: Parameters<typeof renderWorkflowBrowserComponent>[1],
) {
  return renderWorkflowBrowserComponent(
    <div style={{ width: 900, height: 650, position: 'relative' }}>
      <WorkflowCanvas defaultNodes={nodes} defaultViewport={defaultViewport} />
      <PointAndTalk voiceEnabled={voiceEnabled} appId={TEST_APP_ID} close={close} />
    </div>,
    options,
  )
}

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

// spec: workflow-point-and-talk/follow-speech-and-processing-at-the-chosen-point
it('reacts to microphone levels and contracts into a loader until the plan arrives', async () => {
  useTimers()
  await page.viewport(1000, 750)
  const pending = createDeferred<{ text: string }>()
  fake.console.apps.byAppId.workflowDictation.post.mockReturnValueOnce(pending.promise)
  const screen = await renderStage()
  const picker = screen.getByRole('button', { name: 'workflow.pointAndTalk.hint' })
  expect(getComputedStyle(picker.element()).cursor).toContain('data:image/svg+xml')
  await holdPointer(picker, 180, { x: 450, y: 360 }, async () => {
    await expect.element(screen.getByRole('status')).toHaveTextContent('common.voiceInput.speaking')
    const canvas = document.querySelector('canvas')!
    await expect.poll(() => paintedPixelCount(canvas)).toBeGreaterThan(0)
    const quiet = paintedPixelCount(canvas)
    microphone.level = 200
    await expect.poll(() => paintedPixelCount(canvas)).toBeGreaterThan(quiet * 2)
    expect(canvas.parentElement?.parentElement?.getBoundingClientRect().width).toBe(224)
  })
  const canvas = document.querySelector('canvas')!
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect
    .poll(() => canvas.parentElement?.parentElement?.getBoundingClientRect().width)
    .toBe(48)
  pending.resolve({ text: 'move Search here' })
  await expect.element(screen.getByText('move Search here')).toBeVisible()
  await expect
    .element(screen.getByRole('alert'))
    .toHaveTextContent('move s: Unknown node or alias: s')
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.stop' }).click()
  expect(fake.console.apps.byAppId.workflowFragment.post).toHaveBeenCalledOnce()
  expect(canvas.isConnected).toBe(false)
  microphone.level = 0
})

// spec: workflow-point-and-talk/type-without-speech-recognition
it('keeps a long press and subsequent clarification text-only without a speech model', async () => {
  useTimers()
  await page.viewport(1000, 750)
  vi.mocked(startVoiceRecorder).mockClear()
  fake.console.apps.byAppId.workflowFragment.post.mockImplementationOnce(
    clarificationStream('Which node?'),
  )
  const screen = await renderStage({ voiceEnabled: false })
  await holdPointer(screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }), 400)
  expect(startVoiceRecorder).not.toHaveBeenCalled()
  const input = screen.getByRole('textbox')
  await expect
    .element(screen.getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' }))
    .not.toBeInTheDocument()
  await input.fill('Move it')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText('Which node?')).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' }))
    .not.toBeInTheDocument()
  await input.fill('Search')
  await expect.element(screen.getByRole('button', { name: 'common.operation.send' })).toBeEnabled()
})

// spec: workflow-point-and-talk/clarify-by-voice-or-text
it('keeps questions and replies separate and commits once after a typed and a spoken clarification', async () => {
  useTimers()
  await page.viewport(1000, 750)
  const endpoints = fake.console.apps.byAppId
  const generate = endpoints.workflowFragment.post
  for (const clarification of ['Which node?', 'Where should it go?'])
    generate.mockImplementationOnce(clarificationStream(clarification))
  endpoints.workflowDictation.post.mockReturnValueOnce({ text: 'Here' })
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const close = vi.fn()
  const screen = await renderStage({ nodes, close }, { historyStore: { nodes, edges: [] } })
  await screen
    .getByRole('button', { name: 'workflow.pointAndTalk.hint' })
    .click({ position: { x: 100, y: 440 } })
  const input = screen.getByRole('textbox')
  const holdVoice = screen.getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' })
  await expect.element(holdVoice).toBeVisible()
  expect(holdVoice.element().getBoundingClientRect().left).toBeGreaterThanOrEqual(
    input.element().getBoundingClientRect().right,
  )
  await input.fill('Move it')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect.element(screen.getByText('Which node?')).toBeVisible()
  await expect.element(screen.getByText('Move it')).toBeVisible()
  await expect.element(input).toHaveValue('')
  await input.fill('Search')
  await screen.getByRole('button', { name: 'common.operation.send' }).click()
  await expect.element(screen.getByText('Where should it go?')).toBeVisible()
  await expect.element(input).toHaveFocus()
  expect(
    screen
      .getByText('Which node?')
      .element()
      .compareDocumentPosition(screen.getByText('Where should it go?').element()) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  await expect.element(input).toHaveValue('')
  expect(screen.store.temporal.getState().pastStates).toHaveLength(0)
  await screen
    .getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' })
    .click({ delay: 20 })
  await expect.poll(() => close.mock.calls.length).toBe(1)
  expect(generate.mock.calls[2]?.[0].body).toMatchObject({
    instruction: 'Here',
    origin: { x: 100, y: 440 },
    previous_turns: [
      { instruction: 'Move it', clarification: 'Which node?' },
      { instruction: 'Search', clarification: 'Where should it go?' },
    ],
  })
  await vi.advanceTimersByTimeAsync(500)
  await expect
    .poll(() => screen.store.getState().workflowHistory?.nodes[0]?.position)
    .toEqual({ x: 100, y: 440 })
  expect(screen.store.temporal.getState().pastStates).toHaveLength(1)
})

// spec: workflow-point-and-talk/clarify-by-voice-or-text
it('discards a late voice reply when the author cancels clarification', async () => {
  await page.viewport(1000, 750)
  const endpoints = fake.console.apps.byAppId
  const pending = createDeferred<{ text: string }>()
  endpoints.workflowDictation.post.mockReturnValueOnce(pending.promise)
  endpoints.workflowFragment.post.mockImplementationOnce(clarificationStream('Which node?'))
  const close = vi.fn()
  const screen = await renderStage({ close })
  const picker = screen.getByRole('button', { name: 'workflow.pointAndTalk.hint' })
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
  await screen
    .getByRole('button', { name: 'workflow.pointAndTalk.holdToTalk' })
    .click({ delay: 20 })
  await expect.element(screen.getByText('common.voiceInput.converting')).toBeVisible()
  await expect.poll(() => panel.getBoundingClientRect().width).toBeLessThan(48)
  const dot = document
    .querySelector('[data-loading] canvas')!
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

// spec: workflow-point-and-talk/edit-existing-nodes
it('moves the node automatically at the zoom-adjusted point after dictation', async () => {
  useTimers()
  await page.viewport(1000, 750)
  const nodes = [createNode({ id: 's', data: { title: 'Search' } })]
  const close = vi.fn()
  const screen = await renderStage(
    { nodes, close, defaultViewport: { x: 20, y: 10, zoom: 2 } },
    { historyStore: { nodes, edges: [] } },
  )
  await holdPointer(
    screen.getByRole('button', { name: 'workflow.pointAndTalk.hint' }),
    180,
    { x: 700, y: 510 },
    async () => {
      await expect
        .element(screen.getByRole('status'))
        .toHaveTextContent('common.voiceInput.speaking')
    },
  )
  await expect.poll(() => close.mock.calls.length).toBe(1)
  await expect.element(screen.getByRole('textbox')).not.toBeInTheDocument()
  const endpoints = fake.console.apps.byAppId
  expect(endpoints.workflowDictation.post.mock.calls[0]?.[0].body.file.type).toBe('audio/mp3')
  expect(endpoints.workflowFragment.post.mock.calls[0]?.[0].body).toMatchObject({
    instruction: 'move Search here',
    origin: { x: 340, y: 250 },
    nodes: [{ id: 's', position: { x: 0, y: 0 } }],
  })
  await vi.advanceTimersByTimeAsync(500)
  await expect
    .poll(() => screen.store.getState().workflowHistory?.nodes[0]?.position)
    .toEqual({ x: 340, y: 250 })
  expect(screen.store.temporal.getState().pastStates).toHaveLength(1)
})

// spec: workflow-point-and-talk/complete-a-simple-chain-in-one-response
it('offers supported reasoning settings and sends the selection only for the edit', async () => {
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  const nodes = [createNode({ id: 's' })]
  const screen = await renderStage(
    { nodes, voiceEnabled: false },
    { queryClient, historyStore: { nodes, edges: [] } },
  )
  queryClient.setQueryData(
    consoleQuery.workspaces.current.defaultModel.get.queryKey({
      input: { query: { model_type: 'llm' } },
    }),
    { data: createDefaultModelFixture() },
  )
  await screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' }).click()
  const effort = screen.getByRole('combobox', { name: /^Reasoning effort / })
  await expect.element(effort).toHaveAccessibleName('Reasoning effort low')
  await effort.click()
  await page.getByRole('option', { name: 'high' }).click()
  await expect.element(effort).toHaveAccessibleName('Reasoning effort high')
  await screen.getByRole('textbox').fill('Move Search here')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await expect
    .poll(
      () =>
        fake.console.apps.byAppId.workflowFragment.post.mock.calls[0]?.[0].body.reasoning_effort,
    )
    .toBe('high')
  window.localStorage.removeItem('dify-point-and-talk-reasoning-effort')
})

// spec: workflow-point-and-talk/inspect-generation-activity
it('shows measured output and recent calls without obstructing cancellation at the canvas edge', async () => {
  useTimers(true)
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
  const screen = await renderStage({ voiceEnabled: false, close })
  await screen
    .getByRole('button', { name: 'workflow.pointAndTalk.textHint' })
    .click({ position: { x: 885, y: 640 } })
  await screen.getByRole('textbox').fill('Add search')
  await screen.getByRole('button', { name: 'workflowGenerator.workflowGenerator.generate' }).click()
  await vi.advanceTimersByTimeAsync(200)
  const activity = screen.getByRole('button', { name: /^workflow\.pointAndTalk\.activity / })
  await expect.element(activity).toHaveAccessibleName(/42 workflow.pointAndTalk.tokensPerSecond/)
  const cancel = screen.getByRole('button', { name: 'common.operation.cancel' })
  await expect.element(cancel).toHaveFocus()
  expect(activity.element().getBoundingClientRect().bottom).toBeLessThan(
    cancel.element().getBoundingClientRect().top,
  )
  tools.resolve()
  await Promise.resolve()
  await vi.advanceTimersByTimeAsync(200)
  await expect
    .element(
      activity.getByText('workflow.blocks.start → workflow.blocks.llm → workflow.blocks.end'),
    )
    .toBeVisible()
  expect(activity.element().textContent).toContain('list_models')
  const details = page.getByRole('dialog', { name: 'workflow.pointAndTalk.activity' })
  await userEvent.keyboard('{Tab}')
  await expect.element(activity).toHaveFocus()
  await expect.element(details).not.toBeInTheDocument()
  await userEvent.keyboard('{Enter}')
  await expect.element(details).toBeVisible()
  await expect.poll(() => details.element().contains(document.activeElement)).toBe(true)
  await expect.element(details.getByText('82 ms')).toBeVisible()
  await expect.element(details.getByText('workflow.common.running')).toBeVisible()
  await expect.element(details.getByText('list_files')).not.toBeInTheDocument()
  await expect.element(details).not.toHaveTextContent('tokensPerSecond')
  await userEvent.keyboard('{Escape}')
  await expect.element(details).not.toBeInTheDocument()
  await expect.element(activity).toHaveFocus()
  expect(close).not.toHaveBeenCalled()
  await cancel.hover()
  await activity.hover()
  await vi.advanceTimersByTimeAsync(300)
  await expect.element(details).toBeVisible()
  await cancel.click()
  pending.resolve()
  expect(close).toHaveBeenCalledOnce()
})

// spec: workflow-point-and-talk/follow-speech-and-processing-at-the-chosen-point
// spec: workflow-point-and-talk/follow-new-nodes-and-connections
// spec: workflow-point-and-talk/stream-edits-before-completion
it.each(['cancel', 'disconnect', 'complete'])(
  'writes real nodes and connections before completion and keeps them on %s',
  async (reason) => {
    useTimers()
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
        <PointAndTalk voiceEnabled appId={TEST_APP_ID} close={close} />
      </div>,
      { initialStoreState: { rightPanelWidth: 200 } },
    )
    await screen.getByRole('button', { name: 'workflow.pointAndTalk.hint' }).click({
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
    expect(circle.closest('[data-loading]')).toBeTruthy()
    expect(circle.getBoundingClientRect().width).toBeGreaterThanOrEqual(36)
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
    expect(getComputedStyle(circle.querySelector('.i-ri-close-line')!).display).not.toBe('none')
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
    await vi.advanceTimersByTimeAsync(500)
    await expect.poll(() => screen.store.getState().workflowHistory?.edges.length).toBe(1)
  },
)
