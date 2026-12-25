import type { ReactNode } from 'react'
import type { Node } from '../types'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { WorkflowEditorLayout } from '@/app/components/workflow-app/components/workflow-editor-layout'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { ResizableBuilderPanel } from '@/features/dify-builder/panel/resizable-panel'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { createDefaultModelFixture } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { Workflow } from '..'
import DatasetsDetailProvider from '../datasets-detail-store/provider'
import ScrollToSelectedNodeButton from '../header/scroll-to-selected-node-button'
import codeNode from '../nodes/code/default'
import llmNode from '../nodes/llm/default'
import Panel from '../panel'
import { BlockEnum, ControlMode, PromptRole } from '../types'
import { CanvasNodesCatalogProbe } from './canvas-nodes-catalog-probe'
import { createNode, createStartNode } from './fixtures'
import { renderWorkflowBrowserComponent } from './workflow-browser-test-env'

const fake = setupFakeApi({
  console: {
    apps: {
      byAppId: {
        workflow: {
          comments: { get: () => ({ data: [] }), mentionUsers: { get: () => ({ users: [] }) } },
        },
        workflows: {
          defaultWorkflowBlockConfigs: {
            byBlockType: {
              get: ({ params }) =>
                params.block_type === BlockEnum.LLM ? llmNode.defaultValue : codeNode.defaultValue,
            },
          },
          draft: { variables: { get: () => ({ items: [], total: 0 }) } },
        },
      },
    },
    workspaces: {
      current: {
        agentProviders: { get: () => [] },
        defaultModel: { get: () => ({ data: null }) },
        modelProviders: { get: () => ({ data: [] }) },
        models: { modelTypes: { byModelType: { get: () => ({ data: [] }) } } },
      },
    },
  },
})

function BuilderDock({ minimumEditorWidth }: { minimumEditorWidth?: number }) {
  return (
    <ResizableBuilderPanel label="App Builder" minimumEditorWidth={minimumEditorWidth}>
      Builder
    </ResizableBuilderPanel>
  )
}

async function renderEditor({
  mode = 'workflow',
  docked = false,
  withLayout = docked,
  viewportWidth = docked ? 1240 : 1400,
  nodes = [],
  queryClient,
  children,
}: {
  queryClient?: ReturnType<typeof createConsoleQueryWrapper>['queryClient']
  mode?: 'workflow' | 'advanced-chat'
  docked?: boolean
  withLayout?: boolean
  viewportWidth?: number
  nodes?: Node[]
  children?: ReactNode
} = {}) {
  const { NavigationProvider } = createTestNavigation({ url: `/app/${TEST_APP_ID}/workflow` })
  await page.viewport(viewportWidth, 760)
  const editor = (
    <DatasetsDetailProvider nodes={nodes}>
      <Workflow
        nodes={nodes}
        edges={[]}
        viewport={{ x: 0, y: 0, zoom: 1 }}
        sidePanel={
          <Panel
            components={{
              right: nodes.length ? undefined : withLayout ? (
                <aside aria-label="Debug panel" className="relative h-full w-110">
                  <button type="button" className="absolute inset-e-2 top-2">
                    Debug inputs
                  </button>
                </aside>
              ) : (
                <aside style={{ width: 'clamp(520px, 45vw, 540px)' }} />
              ),
            }}
          />
        }
      >
        {children}
      </Workflow>
    </DatasetsDetailProvider>
  )
  const screen = await renderWorkflowBrowserComponent(
    <NavigationProvider>
      <NuqsTestingAdapter>
        <EventEmitterContextProvider>
          <div style={{ width: '100vw', height: '100vh' }}>
            {withLayout ? (
              <WorkflowEditorLayout builderPanel={docked ? BuilderDock : undefined}>
                {editor}
              </WorkflowEditorLayout>
            ) : (
              editor
            )}
          </div>
        </EventEmitterContextProvider>
      </NuqsTestingAdapter>
    </NavigationProvider>,
    {
      queryClient,
      resource: {
        kind: 'app',
        appId: TEST_APP_ID,
        mode,
        collaborationEnabled: !nodes.length,
      },
      initialStoreState: {
        controlMode: nodes.length ? ControlMode.Pointer : ControlMode.Comment,
        environmentVariables: [
          {
            id: 'layout-variable',
            name: 'LAYOUT_VARIABLE',
            value: 'value',
            value_type: 'string',
            description: '',
          },
        ],
      },
      historyStore: { nodes, edges: [] },
    },
  )
  // Even a toolbar-only test must let the mount request reach this test's fake before teardown.
  await expect
    .poll(() => fake.console.apps.byAppId.workflows.draft.variables.get.mock.calls.length)
    .toBeGreaterThan(0)
  return screen
}

it('keeps Point and Talk visible and unavailable in comment mode', async () => {
  const screen = await renderEditor({})
  const toggle = screen.getByRole('button', { name: 'workflow.pointAndTalk.label' })
  await expect.element(toggle).toBeVisible()
  await expect.element(toggle).toHaveAttribute('aria-disabled', 'true')
})

// spec: workflow-point-and-talk/type-without-speech-recognition
it.each(['workflow', 'advanced-chat'] as const)(
  'accepts typed instructions on the %s canvas without a speech model',
  async (mode) => {
    const screen = await renderEditor({
      mode,
      nodes: [createNode({ id: 'start', data: { type: BlockEnum.Start, variables: [] } })],
    })
    const toggle = screen.getByRole('button', { name: 'workflow.pointAndTalk.label' })
    await toggle.click()
    const picker = screen.getByRole('button', { name: 'workflow.pointAndTalk.textHint' })
    await expect.element(picker).toHaveFocus()
    await userEvent.keyboard('{Enter}')
    const input = screen.getByRole('textbox', {
      name: 'workflowGenerator.workflowGenerator.instruction',
    })
    await expect.element(input).toHaveFocus()
    await expect.element(picker).toBeDisabled()
    await input.fill('Add a search node')
    input
      .element()
      .dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', isComposing: true, bubbles: true }),
      )
    await expect.element(input).toHaveValue('Add a search node')
    await userEvent.keyboard('{Escape}')
    await expect.element(toggle).toHaveFocus()
  },
)

// spec: workflow-point-and-talk/open-voice-input-in-either-editor
it.each(['workflow', 'advanced-chat'] as const)(
  'opens voice input from the %s canvas',
  async (mode) => {
    const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
    const screen = await renderEditor({
      queryClient,
      mode,
      nodes: [createNode({ id: 'start', data: { type: BlockEnum.Start, variables: [] } })],
    })
    queryClient.setQueryData(
      consoleQuery.workspaces.current.defaultModel.get.queryKey({
        input: { query: { model_type: 'speech2text' } },
      }),
      { data: createDefaultModelFixture({ model: 'whisper-1', model_type: 'speech2text' }) },
    )
    const button = screen.getByRole('button', { name: 'workflow.pointAndTalk.label' })
    await expect.element(button).toBeVisible()
    const note = screen.getByRole('button', { name: 'workflow.nodes.note.addNote' })
    const aiRect = button.element().getBoundingClientRect()
    const noteRect = note.element().getBoundingClientRect()
    expect(Math.abs(aiRect.left - noteRect.left)).toBeLessThan(3)
    expect(aiRect.top).toBeLessThan(noteRect.top)
    await button.click()
    await expect
      .element(screen.getByRole('status').filter({ hasText: 'workflow.pointAndTalk.hint' }))
      .toBeInTheDocument()
  },
)

it('scrolls to a node added outside the viewport after the canvas loads', async () => {
  const screen = await renderEditor({
    // Leave the Start node visible at the right edge so its successor lands off-screen.
    viewportWidth: 1200,
    nodes: [createStartNode({ position: { x: 930, y: 160 }, data: { variables: [] } })],
    children: (
      <div className="absolute top-4 left-1/2">
        <CanvasNodesCatalogProbe />
        <ScrollToSelectedNodeButton />
      </div>
    ),
  })
  const canvas = screen.getByRole('region', { name: 'app.types.workflow' })
  const add = canvas.getByRole('button', { name: 'workflow.common.addBlock' })
  await expect.element(add).toBeInTheDocument()
  add.element().focus()
  await userEvent.keyboard('{Enter}')
  await screen.getByRole('button', { name: 'workflow.blocks.code' }).click()

  const target = canvas.getByText('workflow.blocks.code', { exact: true })
  await expect.element(target).toBeInTheDocument()
  await expect.element(target).not.toBeInViewport()
  await screen.getByRole('button', { name: 'workflow.panel.scrollToSelectedNode' }).click()
  await expect.element(target).toBeInViewport({ ratio: 1 })
})
it('keeps the debug controls next to the Builder dock as it widens and the window narrows', async () => {
  window.localStorage.removeItem('dify-builder-panel-width')
  const screen = await renderEditor({ docked: true })
  const debug = screen.getByRole('complementary', { name: 'Debug panel' })
  const inputs = debug.getByRole('button', { name: 'Debug inputs' })
  const builder = screen.getByRole('complementary', { name: 'App Builder' })
  const handle = builder.getByRole('separator', { name: 'App Builder' })
  await expect.element(handle).toHaveAttribute('aria-valuenow', '400')

  const bothPanelsFit = () => {
    const debugBounds = debug.element().getBoundingClientRect()
    const builderBounds = builder.element().getBoundingClientRect()
    return (
      debugBounds.left >= 0 &&
      debugBounds.right <= builderBounds.left &&
      builderBounds.right <= document.documentElement.clientWidth
    )
  }
  await expect.poll(bothPanelsFit).toBe(true)
  handle.element().focus()
  await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}')
  await expect.element(handle).toHaveAttribute('aria-valuenow', '432')
  await expect.poll(bothPanelsFit).toBe(true)
  await inputs.click()
  await expect.element(inputs).toHaveFocus()

  await page.viewport(920, 760)
  await expect.element(handle).toHaveAttribute('aria-valuenow', '320')
  await expect.poll(bothPanelsFit).toBe(true)
  await inputs.click()
  await expect.element(inputs).toHaveFocus()
  window.localStorage.removeItem('dify-builder-panel-width')
})

it('keeps the expanded Code editor usable alongside App Builder', async () => {
  window.localStorage.removeItem('dify-builder-panel-width')
  onTestFinished(() => window.localStorage.removeItem('dify-builder-panel-width'))
  const screen = await renderEditor({
    docked: true,
    nodes: [
      createNode({
        id: 'review-code',
        position: { x: 140, y: 140 },
        data: {
          ...codeNode.defaultValue,
          title: 'Review code',
          code: 'def main():\n    return 42',
        },
      }),
    ],
  })
  const builder = screen.getByRole('complementary', { name: 'App Builder' })
  const handle = builder.getByRole('separator', { name: 'App Builder' })
  handle.element().focus()
  await userEvent.keyboard('{Shift>}{ArrowLeft}{ArrowLeft}{/Shift}')
  await expect.element(handle).toHaveAttribute('aria-valuenow', '464')

  await screen.getByText('Review code', { exact: true }).click()
  const panel = screen.getByRole('region', { name: 'Review code workflow.panel.nodePanel' })
  const expand = panel.getByRole('button', { name: 'share.chat.expand' })
  const collapse = panel.getByRole('button', { name: 'share.chat.collapse' })
  const code = panel.getByText('return 42', { exact: true })
  await expect.element(code).toBeVisible()
  await expand.click()
  await expect.element(code).toBeVisible()
  expect(collapse.element().getBoundingClientRect().right).toBeLessThan(
    builder.element().getBoundingClientRect().left,
  )
  await collapse.click()
  await expect.element(expand).toBeVisible()
  await expect.element(code).toBeVisible()
})

it('keeps the expanded LLM chat prompt editor visible inside the node panel without collapsing', async () => {
  const screen = await renderEditor({
    withLayout: true,
    docked: false,
    nodes: [
      createNode({
        id: 'review-llm',
        position: { x: 140, y: 140 },
        data: {
          ...llmNode.defaultValue,
          type: BlockEnum.LLM,
          title: 'Review LLM',
          model: {
            ...llmNode.defaultValue.model,
            provider: 'openai',
            name: 'gpt-4o',
            mode: 'chat',
          },
          prompt_template: [
            {
              id: 'sys-1',
              role: PromptRole.system,
              text: 'You are a helpful reviewer.',
            },
          ],
        },
      }),
    ],
  })

  await screen.getByText('Review LLM', { exact: true }).click()
  const panel = screen.getByRole('region', { name: 'Review LLM workflow.panel.nodePanel' })
  const settingsTabPanel = panel.getByRole('tabpanel')
  const expand = panel.getByRole('button', { name: 'share.chat.expand' })
  const collapse = panel.getByRole('button', { name: 'share.chat.collapse' })
  const promptText = panel.getByText('You are a helpful reviewer.', { exact: true })
  await expect.element(promptText).toBeVisible()
  await expand.click()
  await expect.element(collapse).toBeVisible()
  await expect.element(promptText).toBeVisible()

  await expect
    .poll(() => {
      const areaBounds = settingsTabPanel.element().getBoundingClientRect()
      const collapseBounds = collapse.element().getBoundingClientRect()
      const promptBounds = promptText.element().getBoundingClientRect()
      const editorBox = promptText.element().closest<HTMLElement>('[contenteditable="true"]')
      const editorHeight = editorBox?.parentElement?.getBoundingClientRect().height ?? 0
      return (
        editorHeight > 200 &&
        collapseBounds.top >= areaBounds.top &&
        collapseBounds.right <= areaBounds.right &&
        promptBounds.height > 0 &&
        promptBounds.top >= areaBounds.top &&
        promptBounds.bottom <= areaBounds.bottom
      )
    })
    .toBe(true)

  await collapse.click()
  await expect.element(expand).toBeVisible()
  await expect.element(promptText).toBeVisible()
})

it('keeps the editor horizontally scrollable on narrow viewports when App Builder is closed', async () => {
  const screen = await renderEditor({
    withLayout: true,
    docked: false,
    viewportWidth: 800,
  })
  const debug = screen.getByRole('complementary', { name: 'Debug panel' })
  const inputs = debug.getByRole('button', { name: 'Debug inputs' })
  await expect.element(inputs).toBeVisible()

  const scrollContainer =
    document.querySelector<HTMLElement>('#workflow-container')?.parentElement?.parentElement
  expect(scrollContainer).toBeTruthy()
  await expect.poll(() => scrollContainer!.scrollWidth > scrollContainer!.clientWidth).toBe(true)

  scrollContainer!.scrollLeft = scrollContainer!.scrollWidth - scrollContainer!.clientWidth
  await expect
    .poll(
      () => inputs.element().getBoundingClientRect().right <= document.documentElement.clientWidth,
    )
    .toBe(true)
  await inputs.click()
  await expect.element(inputs).toHaveFocus()
})

it('places comments in bottom-bar padding and keeps a mode button clickable over the draft', async () => {
  const screen = await renderEditor()
  const pointer = screen.getByRole('button', { name: 'workflow.common.pointerMode' })
  const pane = page.elementLocator(document.querySelector('.react-flow__pane')!)
  const canvas = pane.element().getBoundingClientRect()
  await pane.click({ position: { x: 180, y: canvas.height - 4 } })

  const marker = screen.getByRole('button', { name: 'workflow.keyboard.moveDraftComment' })
  await expect.element(marker).toBeVisible()
  const composer = screen.getByPlaceholder('workflowComments.comments.placeholder.add')
  await expect.element(composer).toHaveFocus()
  await userEvent.keyboard('{Escape}')
  await expect.element(marker).not.toBeInTheDocument()

  await pane.click({ position: { x: 180, y: 300 } })
  await expect.element(marker).toBeVisible()
  await userEvent.dragAndDrop(marker, pointer, {
    sourcePosition: { x: 12, y: 12 },
    targetPosition: { x: 16, y: 16 },
  })

  const buttonRect = pointer.element().getBoundingClientRect()
  const x = buttonRect.left + 16
  const y = buttonRect.top + 16
  const markerRect = marker.element().getBoundingClientRect()
  expect(markerRect.left).toBeLessThan(x)
  expect(markerRect.right).toBeGreaterThan(x)
  expect(markerRect.top).toBeLessThan(y)
  expect(markerRect.bottom).toBeGreaterThan(y)
  expect(pointer.element().contains(document.elementFromPoint(x, y))).toBe(true)

  await pointer.click()
  await expect.element(pointer).toHaveAttribute('aria-pressed', 'true')
  await expect.element(marker).not.toBeInTheDocument()
})

it('centers the toolbar above the inspector and adapts the inspector to its available width', async () => {
  const screen = await renderEditor()
  const pointer = screen.getByRole('button', { name: 'workflow.common.pointerMode' })
  await expect.element(pointer).toBeVisible()
  const initialTop = pointer.element().getBoundingClientRect().top

  await screen
    .getByRole('button', { name: 'workflowDebug.debug.variableInspect.trigger.cached' })
    .click()
  const variable = screen.getByRole('button', { name: /^LAYOUT_VARIABLE/ })
  const menu = screen.getByRole('button', { name: 'workflowDebug.debug.variableInspect.title' })
  await expect.element(variable).toBeVisible()
  await expect.element(menu).not.toBeInTheDocument()
  const openedTop = pointer.element().getBoundingClientRect().top
  expect(openedTop).toBeLessThan(initialTop)

  const resize = screen.getByRole('separator', {
    name: 'workflowDebug.debug.variableInspect.title',
  })
  resize.element().focus()
  await userEvent.keyboard('{Shift>}{ArrowUp}{/Shift}')
  await expect.poll(() => pointer.element().getBoundingClientRect().top).toBeLessThan(openedTop)

  await page.viewport(960, 760)
  await expect.element(menu).toBeVisible()
  const inspectorTop = resize.element().getBoundingClientRect().bottom
  await userEvent.pointer({ keys: '[MouseLeft]', coords: { x: 370, y: inspectorTop + 70 } })
  await expect.element(variable).not.toBeInTheDocument()
  await menu.click()
  await expect.element(variable).toBeVisible()
})

it('keeps reporting the side-panel width after leaving version restore', async () => {
  const { store } = await renderEditor()
  await expect.poll(() => store.getState().rightPanelWidth).toBe(540)

  store.getState().setIsRestoring(true)
  const pointer = page.getByRole('button', { name: 'workflow.common.pointerMode' })
  await expect.element(pointer).toBeDisabled()
  store.getState().setIsRestoring(false)
  await expect.element(pointer).toBeEnabled()

  await page.viewport(960, 760)
  await expect
    .poll(() => [store.getState().rightPanelWidth, store.getState().otherPanelWidth])
    .toEqual([520, 520])
})
