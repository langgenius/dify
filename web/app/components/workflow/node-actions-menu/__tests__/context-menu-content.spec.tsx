import { ContextMenu } from '@langgenius/dify-ui/context-menu'
import { detectPlatform } from '@tanstack/react-hotkeys'
import { fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import {
  CANVAS_NODES_STATUS_NAME,
  CanvasNodesCatalogProbe,
} from '@/app/components/workflow/__tests__/canvas-nodes-catalog-probe'
import { createNode } from '@/app/components/workflow/__tests__/fixtures'
import { renderWorkflowFlowComponent } from '@/app/components/workflow/__tests__/workflow-test-env'
import { BlockEnum } from '@/app/components/workflow/types'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { useNodeMetaData } from '../../hooks/use-nodes-meta-data'
import { NodeActionsContextMenuContent } from '../context-menu-content'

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

const canvasNodeIds = () =>
  (screen.getByLabelText(CANVAS_NODES_STATUS_NAME, { selector: 'output' }).textContent ?? '')
    .split(',')
    .filter(Boolean)

const renderContextMenu = (readOnly = false) => {
  const { queryClient } = createConsoleQueryWrapper({ appDslVersion: '0.6.0' })
  seedModelProviderQueries(queryClient)
  const onClose = vi.fn()

  const renderResult = renderWorkflowFlowComponent(
    <>
      <ContextMenu open>
        <NodeActionsContextMenuContent
          id="node-1"
          data={{ type: BlockEnum.Code, title: 'Code Node', desc: '' }}
          onClose={onClose}
          showHelpLink={false}
        />
      </ContextMenu>
      <CanvasNodesCatalogProbe />
    </>,
    {
      initialStoreState: { canvasReadOnly: readOnly },
      nodes: [
        createNode({
          id: 'node-1',
          width: 240,
          height: 80,
          data: { type: BlockEnum.Code, title: 'Code Node' },
        }),
      ],
      edges: [],
      queryClient,
    },
  )

  return { ...renderResult, onClose }
}

describe('NodeActionsContextMenuContent', () => {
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

  async function clickContextMenuItem(name: RegExp) {
    const user = userEvent.setup()
    const { onClose, store } = renderContextMenu()

    await user.click(screen.getByRole('menuitem', { name }))

    expect(onClose).toHaveBeenCalledTimes(1)
    return { store }
  }

  it('runs the copy context-menu item on click', async () => {
    const { store } = await clickContextMenuItem(/workflow\.common\.copy/)

    expect(store.getState().clipboardElements.map((node) => node.id)).toEqual(['node-1'])
    await waitFor(() => expect(canvasNodeIds()).toHaveLength(1))
  })

  it('runs the duplicate context-menu item on click', async () => {
    await clickContextMenuItem(/workflow\.common\.duplicate/)

    await waitFor(() => expect(canvasNodeIds()).toHaveLength(2))
  })

  it('hides editing actions and blocks their shortcuts when the canvas is readonly', () => {
    const { store } = renderContextMenu(true)

    expect(
      screen.queryByRole('menuitem', { name: /workflow\.common\.copy/ }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('menuitem', { name: /workflow\.common\.duplicate/ }),
    ).not.toBeInTheDocument()

    const modifier = detectPlatform() === 'mac' ? { metaKey: true } : { ctrlKey: true }
    const menu = screen.getByRole('menu')
    fireEvent.keyDown(menu, { key: 'c', ...modifier })
    fireEvent.keyDown(menu, { key: 'd', ...modifier })

    expect(store.getState().clipboardElements).toEqual([])
    expect(canvasNodeIds()).toEqual(['node-1'])
  })
})
