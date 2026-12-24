import type {
  AgentInviteOptionResponse,
  AgentInviteOptionsResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { ReactElement, ReactNode } from 'react'
import type { Node as FlowNode } from 'reactflow'
import type { NodeDefault } from '../../types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render as baseRender, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ReactFlow, { ReactFlowProvider, useNodes } from 'reactflow'
import { EditorResourceScope } from '../../editor-resource/provider'
import { createHooksStore, HooksStoreContext } from '../../hooks-store/store'
import { HumanInputMigrationContext } from '../../nodes/human-input-v2/migration/context'
import { BlockEnum } from '../../types'
import Blocks from '../blocks'
import { BlockClassification } from '../types'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

const runtimeState = vi.hoisted(() => ({
  nodes: [] as FlowNode[],
}))

const closedMigrationDialog = {
  ownerId: null,
  nodeCount: 1,
  onConfirm: vi.fn(),
  onOpenChange: vi.fn(),
}

const queryMocks = vi.hoisted(() => ({
  request: vi.fn(),
  toastError: vi.fn(),
}))

// boundary: serve console API requests from the Workflow picker locally.
vi.mock('@/service/base', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/base')>()),
  request: (...args: unknown[]) => queryMocks.request(...args),
}))

vi.mock('@/app/notifications', () => ({
  toast: {
    error: (message: string) => queryMocks.toastError(message),
  },
}))

const createBlock = (
  type: BlockEnum,
  title: string,
  classification: BlockClassification = BlockClassification.Default,
  sort = 0,
): NodeDefault => ({
  metaData: {
    classification,
    sort,
    type,
    title,
    author: 'Dify',
    description: `${title} description`,
  },
  defaultValue: {},
  checkValid: () => ({ isValid: true }),
})

const createInviteOption = (
  overrides: Partial<AgentInviteOptionResponse> & Pick<AgentInviteOptionResponse, 'id' | 'name'>,
): AgentInviteOptionResponse => {
  const { id, name, ...rest } = overrides

  return {
    id,
    name,
    description: rest.description ?? 'Clarification Drafter',
    active_config_snapshot_id: rest.active_config_snapshot_id ?? 'version-1',
    role: rest.role ?? 'Researcher',
    agent_kind: rest.agent_kind ?? 'dify_agent',
    icon: rest.icon ?? 'A',
    icon_background: rest.icon_background ?? '#E9D7FE',
    icon_type: rest.icon_type ?? 'emoji',
    scope: rest.scope ?? 'roster',
    source: rest.source ?? 'workflow',
    status: rest.status ?? 'active',
    ...rest,
  }
}

const createInviteOptionsResponse = (
  agents: AgentInviteOptionResponse[],
): AgentInviteOptionsResponse => ({
  data: agents,
  has_more: false,
  limit: 8,
  page: 1,
  total: agents.length,
})

const createJsonResponse = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: {
      'Content-Type': 'application/json',
    },
  })

const inviteOptionsPath = '/console/api/agent/invite-options'

const mockInviteOptionsResponse = (agents: AgentInviteOptionResponse[]) => {
  queryMocks.request.mockImplementation(async (url: string) => {
    const { pathname } = new URL(url, window.location.origin)
    if (pathname === '/console/api/tags') return createJsonResponse([])
    if (pathname === inviteOptionsPath)
      return createJsonResponse(createInviteOptionsResponse(agents))
    throw new Error(`Unexpected picker request: ${url}`)
  })
}

const getInviteOptionsRequests = () =>
  queryMocks.request.mock.calls
    .map(([url]) => new URL(url, window.location.origin))
    .filter(({ pathname }) => pathname === inviteOptionsPath)

describe('Blocks', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    runtimeState.nodes = []
  })

  it('should render grouped blocks, filter duplicate knowledge-base nodes, and select a block', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()

    runtimeState.nodes = [
      { id: 'knowledge', position: { x: 0, y: 0 }, data: { type: BlockEnum.KnowledgeBase } },
    ]

    render(
      <Blocks
        searchText=""
        onSelect={onSelect}
        availableBlocksTypes={[BlockEnum.LLM, BlockEnum.LoopEnd, BlockEnum.KnowledgeBase]}
        blocks={[
          createBlock(BlockEnum.LLM, 'LLM'),
          createBlock(BlockEnum.LoopEnd, 'Exit Loop', BlockClassification.Logic),
          createBlock(BlockEnum.KnowledgeBase, 'Knowledge Retrieval'),
        ]}
      />,
    )

    const llmButton = screen.getByRole('button', { name: 'LLM' })
    expect(llmButton).toBeInTheDocument()
    expect(llmButton).toHaveAccessibleDescription('LLM description')
    expect(screen.getByText('Exit Loop')).toBeInTheDocument()
    expect(screen.getByText('workflowLogic.nodes.loop.loopNode')).toBeInTheDocument()
    expect(screen.queryByText('Knowledge Retrieval')).not.toBeInTheDocument()

    await user.click(llmButton)

    expect(onSelect).toHaveBeenCalledWith(BlockEnum.LLM)
  })

  it('marks Agent Knowledge Retrieval as beta while Knowledge Retrieval stays unmarked', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    render(
      <Blocks
        searchText=""
        onSelect={onSelect}
        availableBlocksTypes={[BlockEnum.KnowledgeRetrieval, BlockEnum.KnowledgeRetrievalV2]}
        blocks={[
          createBlock(BlockEnum.KnowledgeRetrieval, 'Knowledge Retrieval'),
          createBlock(BlockEnum.KnowledgeRetrievalV2, 'Agent Knowledge Retrieval'),
        ]}
      />,
    )

    const agentKnowledge = screen.getByRole('button', { name: /^Agent Knowledge Retrieval/ })
    expect(agentKnowledge).toHaveTextContent('navigation.menus.status')
    expect(screen.getByRole('button', { name: 'Knowledge Retrieval' })).not.toHaveTextContent(
      'navigation.menus.status',
    )

    await user.click(agentKnowledge)
    expect(onSelect).toHaveBeenCalledWith(BlockEnum.KnowledgeRetrievalV2)
  })

  it('should show the empty state when no block matches the search text', () => {
    render(
      <Blocks
        searchText="missing"
        onSelect={vi.fn()}
        availableBlocksTypes={[BlockEnum.LLM]}
        blocks={[createBlock(BlockEnum.LLM, 'LLM')]}
      />,
    )

    expect(screen.getByText('workflow.tabs.noResult')).toBeInTheDocument()
  })

  it('offers migration instead of insertion for Human Input while a legacy node exists', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    const openMigrationDialog = vi.fn()
    const contextValue = {
      policy: {
        hasLegacyHumanInput: true,
        canAddHumanInputV2: false,
        canAddLegacyHumanInput: false,
        candidateCount: 1 as const,
      },
      canEdit: true,
      pending: false,
      openMigrationDialog,
      releaseDialogOwner: vi.fn(),
      dialog: closedMigrationDialog,
    }
    runtimeState.nodes = [
      {
        id: 'legacy',
        position: { x: 0, y: 0 },
        data: { type: BlockEnum.HumanInput, title: 'Human Input', desc: '' },
      },
    ]

    const { rerender } = render(
      <HumanInputMigrationContext value={contextValue}>
        <Blocks
          searchText="Human"
          onSelect={onSelect}
          availableBlocksTypes={[BlockEnum.HumanInputV2]}
          blocks={[createBlock(BlockEnum.HumanInputV2, 'Human Input')]}
        />
      </HumanInputMigrationContext>,
    )

    const humanInputButton = screen.getByRole('button', { name: /^Human Input/ })
    expect(humanInputButton).toHaveAttribute('aria-expanded', 'false')
    expect(humanInputButton).toHaveAccessibleDescription(
      expect.stringContaining('workflow.nodes.humanInputMigration.disabledReason'),
    )
    expect(screen.getByText('workflow.nodes.humanInputMigration.disabledBadge')).toBeInTheDocument()

    await user.click(humanInputButton)
    expect(onSelect).not.toHaveBeenCalled()
    const card = await screen.findByRole('dialog', { name: 'Human Input' })
    const migrateNow = within(card).getByRole('button', {
      name: /workflow.nodes.humanInputMigration.action.migrateNow/,
    })
    expect(
      within(card).getByText('workflow.nodes.humanInputMigration.preview.description'),
    ).toBeInTheDocument()
    await user.click(migrateNow)
    expect(openMigrationDialog).toHaveBeenCalledTimes(1)

    runtimeState.nodes = []
    rerender(
      <HumanInputMigrationContext value={contextValue}>
        <Blocks
          searchText="Human"
          onSelect={onSelect}
          availableBlocksTypes={[BlockEnum.HumanInputV2]}
          blocks={[createBlock(BlockEnum.HumanInputV2, 'Human Input')]}
        />
      </HumanInputMigrationContext>,
    )
    const enabledButton = screen.getByRole('button', { name: /^Human Input/ })
    await user.click(enabledButton)
    expect(onSelect).toHaveBeenCalledWith(BlockEnum.HumanInputV2)
  })

  it('keeps migration preview guidance read-only when editing is unavailable', async () => {
    const user = userEvent.setup()
    runtimeState.nodes = [
      {
        id: 'legacy',
        position: { x: 0, y: 0 },
        data: { type: BlockEnum.HumanInput, title: 'Human Input', desc: '' },
      },
    ]

    render(
      <HumanInputMigrationContext
        value={{
          policy: {
            hasLegacyHumanInput: true,
            canAddHumanInputV2: false,
            canAddLegacyHumanInput: false,
            candidateCount: 1,
          },
          canEdit: false,
          pending: false,
          openMigrationDialog: vi.fn(),
          releaseDialogOwner: vi.fn(),
          dialog: closedMigrationDialog,
        }}
      >
        <Blocks
          searchText="Human"
          onSelect={vi.fn()}
          availableBlocksTypes={[BlockEnum.HumanInputV2]}
          blocks={[createBlock(BlockEnum.HumanInputV2, 'Human Input')]}
        />
      </HumanInputMigrationContext>,
    )

    await user.hover(screen.getByRole('button', { name: /^Human Input/ }))
    expect(
      await screen.findByText('workflow.nodes.humanInputMigration.preview.description'),
    ).toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: /workflow.nodes.humanInputMigration.action.migrateNow/,
      }),
    ).not.toBeInTheDocument()
  })

  it('opens the agent selector on Agent block hover', async () => {
    const user = userEvent.setup()
    mockInviteOptionsResponse([])
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    })
    const hooksStore = createHooksStore({})

    render(
      <QueryClientProvider client={queryClient}>
        <HooksStoreContext value={hooksStore}>
          <Blocks
            searchText=""
            onSelect={vi.fn()}
            availableBlocksTypes={[BlockEnum.AgentV2]}
            blocks={[createBlock(BlockEnum.AgentV2, 'Agent')]}
          />
        </HooksStoreContext>
      </QueryClientProvider>,
    )

    const agentBlock = screen.getByRole('button', { name: /^Agent$/ })

    await user.hover(agentBlock)

    expect(
      await screen.findByRole('dialog', { name: 'agentRoster.roster.nodeSelector.dialogLabel' }),
    ).toBeInTheDocument()
    // Wait for the hover query to settle before the next test resets its request spy.
    expect(await screen.findByText('agentRoster.roster.empty')).toBeInTheDocument()
  })

  it('opens the agent selector from the Agent block and selects an agent', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    mockInviteOptionsResponse([
      createInviteOption({
        id: 'agent-1',
        name: 'Nadia',
      }),
    ])

    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    })
    const hooksStore = createHooksStore({})

    render(
      <QueryClientProvider client={queryClient}>
        <HooksStoreContext value={hooksStore}>
          <Blocks
            searchText=""
            onSelect={onSelect}
            availableBlocksTypes={[BlockEnum.LLM, BlockEnum.AgentV2]}
            blocks={[
              createBlock(BlockEnum.LLM, 'LLM', BlockClassification.Default, 0),
              createBlock(BlockEnum.AgentV2, 'Agent', BlockClassification.Default, 3),
            ]}
          />
        </HooksStoreContext>
      </QueryClientProvider>,
    )

    expect(
      screen.getByText('Agent').compareDocumentPosition(screen.getByText('LLM')) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()

    await user.click(screen.getByRole('button', { name: /Agent/ }))

    expect(
      await screen.findByRole('dialog', { name: 'agentRoster.roster.nodeSelector.dialogLabel' }),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('searchbox', { name: 'agentRoster.roster.searchLabel' }),
    ).toBeInTheDocument()
    expect(await screen.findByText('Nadia')).toBeInTheDocument()
    expect(screen.getByText('Researcher')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Nadia.*Researcher/ }))

    expect(onSelect).toHaveBeenCalledWith(BlockEnum.AgentV2, {
      agent_binding: {
        binding_type: 'roster_agent',
        agent_id: 'agent-1',
      },
      agent_node_kind: 'dify_agent',
      version: '2',
    })
    expect(
      getInviteOptionsRequests().map((url) => Object.fromEntries(url.searchParams)),
    ).toMatchObject([{ app_id: 'app-1', limit: '8', page: '1' }])
  })

  it('should refresh Agent v2 roster options when the selector is reopened', async () => {
    const user = userEvent.setup()
    mockInviteOptionsResponse([createInviteOption({ id: 'agent-1', name: 'Nadia' })])
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
          staleTime: 5 * 60 * 1000,
        },
      },
    })
    const hooksStore = createHooksStore({})

    render(
      <QueryClientProvider client={queryClient}>
        <HooksStoreContext value={hooksStore}>
          <Blocks
            searchText=""
            onSelect={vi.fn()}
            availableBlocksTypes={[BlockEnum.AgentV2]}
            blocks={[createBlock(BlockEnum.AgentV2, 'Agent', BlockClassification.Default, 3)]}
          />
        </HooksStoreContext>
      </QueryClientProvider>,
    )

    await user.click(screen.getByRole('button', { name: /Agent/ }))
    expect(await screen.findByText('Nadia')).toBeInTheDocument()

    await user.click(screen.getByRole('searchbox', { name: 'agentRoster.roster.searchLabel' }))
    await user.keyboard('{Escape}')
    await waitFor(() => {
      expect(
        screen.queryByRole('dialog', { name: 'agentRoster.roster.nodeSelector.dialogLabel' }),
      ).not.toBeInTheDocument()
    })

    mockInviteOptionsResponse([
      createInviteOption({ id: 'agent-2', name: 'Bruno', role: 'Planner' }),
    ])
    await user.click(screen.getByRole('button', { name: /Agent/ }))

    expect(await screen.findByText('Bruno')).toBeInTheDocument()
    expect(screen.getByText('Planner')).toBeInTheDocument()
    expect(getInviteOptionsRequests()).toHaveLength(2)
    expect(screen.queryByText('Nadia')).not.toBeInTheDocument()
  })

  it('does not select an Agent v2 roster agent without active config snapshot', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    mockInviteOptionsResponse([
      createInviteOption({
        id: 'agent-1',
        name: 'Nadia',
        active_config_snapshot_id: null,
      }),
    ])

    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    })
    const hooksStore = createHooksStore({})

    render(
      <QueryClientProvider client={queryClient}>
        <HooksStoreContext value={hooksStore}>
          <Blocks
            searchText=""
            onSelect={onSelect}
            availableBlocksTypes={[BlockEnum.AgentV2]}
            blocks={[createBlock(BlockEnum.AgentV2, 'Agent', BlockClassification.Default, 3)]}
          />
        </HooksStoreContext>
      </QueryClientProvider>,
    )

    await user.click(screen.getByRole('button', { name: /Agent/ }))
    expect(await screen.findByText('Nadia')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Nadia.*Researcher/ }))

    expect(screen.getByRole('button', { name: /Nadia.*Researcher/ })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    expect(screen.getByText('workflow.nodes.agent.modelNotSelected')).toBeInTheDocument()
    expect(queryMocks.toastError).not.toHaveBeenCalled()
    expect(onSelect).not.toHaveBeenCalled()
  })

  it('inserts an inline Agent v2 node from the selector start action', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    mockInviteOptionsResponse([])
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    })
    const hooksStore = createHooksStore({})

    render(
      <QueryClientProvider client={queryClient}>
        <HooksStoreContext value={hooksStore}>
          <Blocks
            searchText=""
            onSelect={onSelect}
            availableBlocksTypes={[BlockEnum.AgentV2]}
            blocks={[createBlock(BlockEnum.AgentV2, 'Agent', BlockClassification.Default, 3)]}
          />
        </HooksStoreContext>
      </QueryClientProvider>,
    )

    await user.click(screen.getByRole('button', { name: /Agent/ }))
    const consoleLink = await screen.findByRole('link', {
      name: 'agentRoster.roster.nodeSelector.manageInAgentConsole',
    })
    expect(consoleLink).toHaveAttribute('href', '/agents')
    expect(consoleLink).toHaveAttribute('target', '_blank')
    expect(consoleLink).toHaveAttribute('rel', 'noopener noreferrer')
    await user.click(
      await screen.findByRole('button', {
        name: 'agentRoster.roster.nodeSelector.startFromScratch',
      }),
    )

    expect(onSelect).toHaveBeenCalledWith(BlockEnum.AgentV2, {
      agent_binding: {
        binding_type: 'inline_agent',
      },
      agent_node_kind: 'dify_agent',
      version: '2',
    })
  })
})

function ReadyBlocks({ children }: { children: ReactNode }) {
  const nodes = useNodes()
  return nodes.length === runtimeState.nodes.length ? children : null
}

function render(ui: ReactElement) {
  return baseRender(ui, {
    wrapper: ({ children }) => (
      <EditorResourceScope
        resource={{ kind: 'app', collaborationEnabled: false, appId: 'app-1', mode: 'workflow' }}
      >
        <ReactFlowProvider>
          <ReactFlow nodes={runtimeState.nodes} edges={[]} />
          <ReadyBlocks>{children}</ReadyBlocks>
        </ReactFlowProvider>
      </EditorResourceScope>
    ),
  })
}
