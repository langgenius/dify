import type { ReactNode } from 'react'
import type { Node } from '../types'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page, userEvent } from 'vite-plus/test/browser'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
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
import humanInputNode from '../nodes/human-input/default'
import { UserActionButtonType } from '../nodes/human-input/types'
import llmNode from '../nodes/llm/default'
import Panel from '../panel'
import { nodePanelWidthStorage } from '../persistence/local-storage-options'
import { BlockEnum, PromptRole } from '../types'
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

async function renderEditor({
  mode = 'workflow',
  viewportWidth = 1400,
  nodes = [],
  queryClient,
  children,
}: {
  queryClient?: ReturnType<typeof createConsoleQueryWrapper>['queryClient']
  mode?: 'workflow' | 'advanced-chat'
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
              right: nodes.length ? undefined : (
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
          <div style={{ width: '100vw', height: '100vh' }}>{editor}</div>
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
        isCommentMode: !nodes.length,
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

it('keeps the expanded LLM chat prompt editor visible inside the node panel without collapsing', async () => {
  const screen = await renderEditor({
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

it('resizes the node panel and moves its form preview during a drag, then stores the width on release', async () => {
  const screen = await renderEditor({
    viewportWidth: 1600,
    nodes: [
      createNode({
        id: 'approval',
        position: { x: 140, y: 140 },
        data: {
          ...humanInputNode.defaultValue,
          type: BlockEnum.HumanInput,
          title: 'Approval',
          form_content: 'Review this request',
          user_actions: [
            { id: 'approve', title: 'Approve', button_style: UserActionButtonType.Primary },
          ],
        },
      }),
    ],
  })
  await screen.getByText('Approval', { exact: true }).click()
  const panel = screen.getByRole('region', { name: 'Approval workflow.panel.nodePanel' })
  const handle = screen.getByRole('separator', { name: 'workflow.panel.nodePanel' })
  await expect.element(handle).toHaveAttribute('aria-valuenow', '400')
  await panel
    .getByRole('button', { name: 'workflowHumanInput.nodes.humanInput.formContent.preview' })
    .click()
  const previewAction = panel.getByRole('button', { name: 'Approve', exact: true })
  await expect.element(previewAction).toBeVisible()
  const previewLeft = previewAction.element().getBoundingClientRect().left
  const bounds = handle.element().getBoundingClientRect()
  const x = bounds.left + bounds.width / 2
  const y = bounds.top + bounds.height / 2

  await userEvent.pointer([
    { keys: '[MouseLeft>]', coords: { x, y } },
    { coords: { x: x - 60, y } },
  ])
  await expect.element(handle).toHaveAttribute('aria-valuenow', '460')
  // The panel follows the pointer without easing behind it.
  expect(panel.element().getBoundingClientRect().width).toBe(460)
  expect(previewAction.element().getBoundingClientRect().left).toBe(previewLeft - 60)
  expect(nodePanelWidthStorage.get()).toBe(400)

  await userEvent.pointer({ keys: '[/MouseLeft]' })
  await expect.poll(() => nodePanelWidthStorage.get()).toBe(460)
  expect(panel.element().getBoundingClientRect().width).toBe(460)

  // The preference is in charge again once the drag ends.
  nodePanelWidthStorage.set(500)
  await expect.element(handle).toHaveAttribute('aria-valuenow', '500')
})
