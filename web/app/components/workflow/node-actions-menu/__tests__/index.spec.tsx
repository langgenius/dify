import type { ToolNodeType } from '../../nodes/tool/types'
import type { Node } from '../../types'
import { detectPlatform } from '@tanstack/react-hotkeys'
import { fireEvent, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { CollectionType } from '@/app/components/tools/types'
import {
  CANVAS_NODES_STATUS_NAME,
  CanvasNodesCatalogProbe,
} from '@/app/components/workflow/__tests__/canvas-nodes-catalog-probe'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum, NodeRunningStatus } from '@/app/components/workflow/types'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { seedToolProviders } from '@/test/console/tool-providers'
import { useNodeMetaData } from '../../hooks/use-nodes-meta-data'
import { NodeActionsMenu } from '../index'

// Node metadata comes from the per-app block registry, which has its own suite.
vi.mock('../../hooks/use-nodes-meta-data', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../hooks/use-nodes-meta-data')>()

  return {
    ...actual,
    useNodeMetaData: vi.fn(),
  }
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.tools.workflow.get': async () => [],
    }),
  }
})

vi.mock('../change-block-popup', () => ({
  ChangeBlockPopup: () => <div data-testid="node-actions-change-block" />,
}))

const mockUseNodeMetaData = vi.mocked(useNodeMetaData)

const toolProvider = createToolProviderFixture({
  id: 'provider-id',
  name: 'test-provider',
  allow_delete: true,
  team_credentials: {},
  is_team_authorization: false,
})
const makeToolData = (overrides: Partial<ToolNodeType> = {}): ToolNodeType => ({
  title: 'Tool node',
  desc: '',
  type: BlockEnum.Tool,
  provider_id: toolProvider.id,
  provider_name: toolProvider.name,
  provider_type: CollectionType.builtIn,
  tool_name: 'test-tool',
  tool_label: 'Test tool',
  tool_parameters: {},
  tool_configurations: {},
  ...overrides,
})

const canvasNodes = () => screen.getByRole('status', { name: CANVAS_NODES_STATUS_NAME }).textContent
const renderComponent = (
  showHelpLink: boolean = true,
  onOpenChange?: (open: boolean) => void,
  readOnly = false,
  data: Node['data'] = { title: 'Code Node', desc: '', type: BlockEnum.Code },
) => {
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  seedModelProviderQueries(queryClient)
  seedToolProviders(queryClient, {
    builtInTools: [toolProvider],
    customTools: [],
    workflowTools: [],
    mcpTools: [],
  })
  const content = (nodeData: Node['data']) => (
    <>
      <NodeActionsMenu
        id="node-1"
        data={nodeData}
        triggerClassName="node-actions-trigger"
        onOpenChange={onOpenChange}
        showHelpLink={showHelpLink}
      />
      <CanvasNodesCatalogProbe />
    </>
  )
  const view = renderWorkflowFlowComponent(content(data), {
    initialStoreState: { canvasReadOnly: readOnly },
    nodes: [
      createNode({
        id: 'node-1',
        width: 240,
        height: 80,
        data,
      }),
    ],
    edges: [],
    queryClient,
  })
  return { ...view, update: (nodeData: Node['data']) => view.rerender(content(nodeData)) }
}

describe('NodeActionsMenu', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockUseNodeMetaData.mockReturnValue({
      isTypeFixed: false,
      isSingleton: false,
      isUndeletable: false,
      description: 'Node description',
      author: 'Dify',
      helpLinkUri: 'https://docs.example.com/node',
    })
  })

  it('should open the dropdown and trigger single-run actions', async () => {
    const user = userEvent.setup()
    const onOpenChange = vi.fn()
    const { store } = renderComponent(true, onOpenChange)

    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))

    expect(onOpenChange).toHaveBeenCalledWith(true, expect.anything())
    expect(screen.getByText('workflow.panel.runThisStep')).toBeInTheDocument()
    expect(screen.getByText('Node description')).toBeInTheDocument()

    await user.click(screen.getByText('workflow.panel.runThisStep'))

    expect(canvasNodes()).toBe('node-1*')
    expect(store.getState().initShowLastRunTab).toBe(true)
    expect(store.getState().pendingSingleRun).toEqual({ nodeId: 'node-1', action: 'run' })
  })

  it('blocks a tool run in the menu when Workspace authorization is missing', async () => {
    const user = userEvent.setup()
    const { store } = renderComponent(true, undefined, false, makeToolData())
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    const run = screen.getByRole('menuitem', { name: 'workflow.panel.runThisStep' })

    expect(run).toHaveAttribute('aria-disabled', 'true')
    expect(run).toHaveAttribute(
      'aria-description',
      'workflow.panel.configureWorkspaceAuthorization',
    )
    await user.click(run)

    expect(store.getState().pendingSingleRun).toBeUndefined()
    expect(store.getState().initShowLastRunTab).toBe(false)
    expect(canvasNodes()).toBe('node-1')
    expect(screen.getByRole('menu')).toBeInTheDocument()
  })

  it('updates the open menu when the saved App user test credential is removed', async () => {
    const user = userEvent.setup()
    const data = makeToolData({
      credential_source: 'end_user',
      end_user_auth: { allowed_credential_types: ['api-key'], purpose: 'Connect app users' },
      test_credential_id: 'credential-1',
    })
    const { store, update } = renderComponent(true, undefined, false, data)
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    expect(
      screen.getByRole('menuitem', { name: 'workflow.panel.runThisStep' }),
    ).not.toHaveAttribute('aria-disabled', 'true')
    update(makeToolData({ ...data, test_credential_id: null }))
    const run = screen.getByRole('menuitem', { name: 'workflow.panel.runThisStep' })
    expect(run).toHaveAttribute('aria-disabled', 'true')
    expect(run).toHaveAttribute('aria-description', 'workflow.panel.configureTestRunConnection')
    await user.click(run)
    expect(store.getState().pendingSingleRun).toBeUndefined()
    expect(canvasNodes()).toBe('node-1')
  })

  it('keeps the menu stop action available when Workspace authorization is missing', async () => {
    const user = userEvent.setup()
    const { store } = renderComponent(
      true,
      undefined,
      false,
      makeToolData({ _singleRunningStatus: NodeRunningStatus.Running }),
    )
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    const stop = screen.getByRole('menuitem', {
      name: 'workflowDebug.debug.variableInspect.trigger.stop',
    })

    expect(stop).not.toHaveAttribute('aria-disabled', 'true')
    await user.click(stop)

    expect(store.getState().pendingSingleRun).toEqual({ nodeId: 'node-1', action: 'stop' })
    expect(canvasNodes()).toBe('node-1*')
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  async function triggerFocusedMenuShortcut(key: string) {
    const user = userEvent.setup()
    const { container, store } = renderComponent()
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.keyboard('{ArrowDown}')
    const focusedItem = document.activeElement
    expect(focusedItem).toHaveAttribute('role', 'menuitem')
    expect(container.contains(focusedItem)).toBe(false)

    const mod = detectPlatform() === 'mac' ? 'Meta' : 'Control'
    await user.keyboard(key.length === 1 ? `{${mod}>}${key}{/${mod}}` : `{${key}}`)
    return { store }
  }

  async function clickMoreMenuItem(name: RegExp) {
    const user = userEvent.setup()
    const { store } = renderComponent()
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.click(screen.getByRole('menuitem', { name }))
    return { store }
  }

  it('runs c from the focused portalled node menu', async () => {
    const { store } = await triggerFocusedMenuShortcut('c')

    expect(store.getState().clipboardElements.map((node) => node.id)).toEqual(['node-1'])
    expect(canvasNodes().split(',').filter(Boolean)).toHaveLength(1)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it.each([
    { key: 'd', nodeCount: 2 },
    { key: 'Delete', nodeCount: 0 },
    { key: 'Backspace', nodeCount: 0 },
  ])('runs $key from the focused portalled node menu', async ({ key, nodeCount }) => {
    await triggerFocusedMenuShortcut(key)

    expect(canvasNodes().split(',').filter(Boolean)).toHaveLength(nodeCount)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('runs the copy menu item on click', async () => {
    const { store } = await clickMoreMenuItem(/workflow\.common\.copy/)

    expect(store.getState().clipboardElements.map((node) => node.id)).toEqual(['node-1'])
    expect(canvasNodes().split(',').filter(Boolean)).toHaveLength(1)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('runs the duplicate menu item on click', async () => {
    await clickMoreMenuItem(/workflow\.common\.duplicate/)

    expect(canvasNodes().split(',').filter(Boolean)).toHaveLength(2)
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('leaves composition alone and consumes held shortcuts without repeating the action', async () => {
    const user = userEvent.setup()
    renderComponent()
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.keyboard('{ArrowDown}')
    const item = document.activeElement!
    const modifier = detectPlatform() === 'mac' ? { metaKey: true } : { ctrlKey: true }
    const composing = new KeyboardEvent('keydown', {
      key: 'd',
      ...modifier,
      isComposing: true,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, composing)
    expect(composing.defaultPrevented).toBe(false)
    const repeat = new KeyboardEvent('keydown', {
      key: 'd',
      ...modifier,
      repeat: true,
      bubbles: true,
      cancelable: true,
    })
    fireEvent(item, repeat)
    expect(repeat.defaultPrevented).toBe(true)
    expect(canvasNodes()).toBe('node-1')
    expect(screen.getByRole('menu')).toBeInTheDocument()
  })

  it('does not run unavailable editing shortcuts from a readonly node menu', async () => {
    const user = userEvent.setup()
    const { store } = renderComponent(true, undefined, true)
    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))
    await user.keyboard('{ArrowDown}')
    const mod = detectPlatform() === 'mac' ? 'Meta' : 'Control'
    await user.keyboard(`{${mod}>}cd{/${mod}}{Delete}`)
    expect(store.getState().clipboardElements).toEqual([])
    expect(canvasNodes()).toBe('node-1')
  })

  it('should hide single-run actions when nodes are readonly', async () => {
    const user = userEvent.setup()

    renderComponent(true, undefined, true)

    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))

    expect(screen.queryByText('workflow.panel.runThisStep')).not.toBeInTheDocument()
  })

  it('should hide the help link when showHelpLink is false', async () => {
    const user = userEvent.setup()
    renderComponent(false)

    await user.click(screen.getByRole('button', { name: 'common.operation.more' }))

    expect(screen.queryByText('workflow.panel.helpLink')).not.toBeInTheDocument()
    expect(screen.getByText('Node description')).toBeInTheDocument()
  })
})
