import type { AgentAppPartial } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentRosterListState } from '../agent-roster-list'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { toast } from '@/app/notifications'
import { AgentPermission } from '@/features/agent-v2/acl'
import { consoleQuery } from '@/service/console'
import { renderWithConsoleQuery as renderWithConsoleQueryWithoutRouter } from '@/test/console/query-data'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createRouterTestRenderer } from '@/test/navigation'
import { AgentRosterList } from '../agent-roster-list'

const renderWithConsoleQuery = createRouterTestRenderer(renderWithConsoleQueryWithoutRouter)

const { duplicateAgentMutationFn, checkReferences } = vi.hoisted(() => ({
  checkReferences: vi.fn(),
  duplicateAgentMutationFn: vi.fn(),
}))
const workspacePermissions = vi.hoisted(() => ({ canCreate: true }))
vi.mock('@/features/agent-v2/permissions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/agent-v2/permissions')>()),

  useCanCreateAgents: () => workspacePermissions.canCreate,
}))

const exportAppDslMock = vi.hoisted(() => vi.fn())
const exportAppDslState = vi.hoisted(() => ({ isExporting: false }))

vi.mock('@/app/components/app/use-export-app-dsl', () => ({
  useExportAppDsl: () => ({
    exportAppDsl: exportAppDslMock,
    isExporting: exportAppDslState.isExporting,
  }),
}))

vi.mock('@/hooks/use-timestamp', () => ({
  default: () => ({
    formatTime: () => '06/12/2026 12:00:00 PM',
  }),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.copy.post': duplicateAgentMutationFn,
      'agent.byAgentId.referencingWorkflows.get': checkReferences,
      'tags.get': () => [],
    }),
  }
})

const createAgent = (overrides: Partial<AgentAppPartial> = {}): AgentAppPartial => ({
  permission_keys: Object.values(AgentPermission),
  active_config_is_published: false,
  app_id: 'app-1',
  description: 'Find and summarize market materials.',
  id: 'agent-1',
  icon: '🧸',
  icon_background: '#F5F3FF',
  icon_type: 'emoji',
  icon_url: null,
  mode: 'agent',
  name: 'Research Agent',
  published_reference_count: 0,
  published_references: [],
  role: 'Research Assistant',
  ...overrides,
})

const renderState = (state: AgentRosterListState, queryOptions: ConsoleQueryTestOptions = {}) =>
  renderWithConsoleQuery(
    <>
      <h1 id="agent-roster-title">Agents</h1>
      <AgentRosterList
        aria-labelledby="agent-roster-title"
        state={state}
        onOpenTagManagement={vi.fn()}
      />
    </>,
    queryOptions,
  )

type ReadyState = Extract<AgentRosterListState, { status: 'ready' }>

const renderList = (
  agents: AgentAppPartial[],
  overrides: Partial<ReadyState> = {},
  queryOptions: ConsoleQueryTestOptions = {},
) =>
  renderState(
    {
      status: 'ready',
      agents,
      emptyState: 'roster',
      footer: { status: 'none' },
      isFetching: false,
      ...overrides,
    },
    queryOptions,
  )

describe('AgentRosterList', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    workspacePermissions.canCreate = true
    checkReferences.mockResolvedValue({ data: [] })
    vi.spyOn(toast, 'error').mockReturnValue('toast-id')
    vi.spyOn(toast, 'success').mockReturnValue('toast-id')
    vi.spyOn(toast, 'warning').mockReturnValue('toast-id')
    duplicateAgentMutationFn.mockResolvedValue(
      createAgent({
        id: 'agent-copy',
        name: 'Research Agent copy',
      }),
    )
    exportAppDslMock.mockResolvedValue(undefined)
    exportAppDslState.isExporting = false
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('exposes each agent card with its name, draft status, and description', () => {
    renderList([createAgent()])

    const list = screen.getByRole('list', { name: 'agentRoster.roster.listLabel' })
    expect(screen.getByRole('region', { name: 'Agents' })).toContainElement(list)
    const card = within(list).getByRole('listitem', { name: 'Research Agent' })
    const cardLink = within(card).getByRole('link', { name: 'Research Agent' })

    expect(within(card).getByText('Research Assistant')).toBeInTheDocument()
    expect(cardLink).toHaveAttribute('href', '/agents/agent-1/configure')
    expect(cardLink).toHaveAccessibleDescription(
      'agentRoster.roster.usageStatus.draft Find and summarize market materials.',
    )
  })

  it('links an access-config-only agent to access-config on Enterprise with RBAC enabled', () => {
    renderList(
      [createAgent({ permission_keys: [AgentPermission.AccessConfig] })],
      {},
      { systemFeatures: { deployment_edition: 'ENTERPRISE', rbac_enabled: true } },
    )

    expect(screen.getByRole('link', { name: 'Research Agent' })).toHaveAttribute(
      'href',
      '/agents/agent-1/access-config',
    )
  })

  it('does not link an access-config-only agent to access-config on Cloud', () => {
    renderList(
      [createAgent({ permission_keys: [AgentPermission.AccessConfig] })],
      {},
      { systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: true } },
    )

    expect(screen.queryByRole('link', { name: 'Research Agent' })).not.toBeInTheDocument()
  })

  it('only renders the draft badge for unpublished agents', () => {
    renderList([
      createAgent({
        active_config_is_published: true,
        id: 'agent-published',
        name: 'Published Agent',
        published_reference_count: 1,
      }),
      createAgent({
        id: 'agent-draft',
        name: 'Draft Agent',
        published_reference_count: 0,
      }),
    ])

    expect(screen.getByText('agentRoster.roster.usageStatus.draft')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Published Agent' })).toBeInTheDocument()
    expect(screen.queryByText('agentRoster.roster.usageStatus.inUse')).not.toBeInTheDocument()
    expect(screen.queryByText('agentRoster.roster.status.active')).not.toBeInTheDocument()
  })

  it('explains how to recover from a filtered empty result', () => {
    renderList([], { emptyState: { type: 'filtered', onClearFilters: vi.fn() } })

    expect(
      screen.getByRole('heading', { name: 'agentRoster.roster.emptySearch' }),
    ).toBeInTheDocument()
    expect(screen.getByText('agentRoster.roster.emptySearchDescription')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'agentRoster.roster.clearFilters' }),
    ).toBeInTheDocument()
  })

  it('shows the initial empty roster without offering to clear filters', () => {
    renderList([])

    expect(screen.getByRole('heading', { name: 'agentRoster.roster.empty' })).toBeInTheDocument()
    expect(screen.queryByText('agentRoster.roster.emptySearchDescription')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'agentRoster.roster.clearFilters' }),
    ).not.toBeInTheDocument()
  })

  it('announces a loading error and lets the user retry', async () => {
    const user = userEvent.setup()
    const onRetry = vi.fn()
    renderState({ status: 'error', onRetry })

    expect(
      screen.getByRole('alert', { name: 'agentRoster.roster.loadingError' }),
    ).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(onRetry).toHaveBeenCalledOnce()
  })

  it('preserves loaded cards and exposes a retry action when the next page fails', async () => {
    const user = userEvent.setup()
    const onLoadMore = vi.fn()
    renderList([createAgent()], {
      footer: { status: 'error', onRetry: onLoadMore },
    })

    expect(screen.getByRole('listitem', { name: 'Research Agent' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('agentRoster.roster.loadingError')

    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(onLoadMore).toHaveBeenCalledOnce()
  })

  it('opens published workflow references from the card reference trigger', async () => {
    const user = userEvent.setup()
    renderList([
      createAgent({
        published_reference_count: 1,
        published_references: [
          {
            app_id: 'workflow-app-id',
            app_icon: '🐍',
            app_icon_background: '#E9F8D8',
            app_icon_type: 'emoji',
            app_name: 'RFP Review Flow',
          },
        ],
      }),
    ])

    await user.click(
      screen.getByRole('button', { name: /agentRoster\.roster\.references\.trigger.*1/ }),
    )

    const workflowLink = screen.getByRole('menuitem', { name: /RFP Review Flow/ })
    expect(workflowLink).toHaveAttribute('href', '/app/workflow-app-id/workflow')
    expect(workflowLink).toHaveAttribute('target', '_blank')
    expect(workflowLink).toHaveAttribute('rel', 'noopener noreferrer')
    expect(screen.getByText(/agentRoster\.roster\.references\.label/)).toBeInTheDocument()
  })

  // spec: agent-v2-access/count-direct-agent-app-callers-once
  it('counts direct callers once, skips self and opens the Agent rather than its backing app', async () => {
    const user = userEvent.setup()
    const caller = { app_id: 'parent-app', agent_id: 'parent', app_name: 'Report Agent' }
    renderList([
      createAgent({
        published_reference_count: 1,
        published_references: [{ app_name: 'Report workflow', app_id: 'workflow' }],
        agent_app_references: [
          caller,
          caller,
          { ...caller, app_id: 'workflow', agent_id: 'overlap' },
          { ...caller, app_id: 'app-1', agent_id: 'agent-1', app_name: 'Research Agent' },
        ],
      }),
    ])
    await user.click(screen.getByRole('button', { name: /agentRoster.*references.*2/ }))
    expect(screen.getAllByRole('menuitem')).toHaveLength(2)
    expect(screen.getByRole('menuitem', { name: /Report Agent/ })).toHaveAttribute(
      'href',
      '/agents/parent/configure',
    )
    expect(screen.getByRole('menuitem', { name: /Report workflow/ })).toHaveAttribute(
      'href',
      '/app/workflow/workflow',
    )
  })

  // spec: agent-v2-access/count-direct-agent-app-callers-once
  it('does not require Preview to delete and only shows callers returned with the roster', async () => {
    const user = userEvent.setup()
    renderList([
      createAgent({
        permission_keys: [AgentPermission.Delete],
        agent_app_references: [
          { agent_id: 'parent', app_id: 'parent-app', app_name: 'Billing Agent' },
        ],
      }),
    ])
    await user.click(screen.getByRole('button', { name: /roster.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: 'common.operation.delete' }))
    const dialog = within(await screen.findByRole('alertdialog'))
    expect(dialog.getByText('Billing Agent')).toBeInTheDocument()
    expect(dialog.getByText('agentRoster.roster.references.agentImpact')).toBeInTheDocument()
    await user.click(dialog.getByRole('button', { name: 'common.operation.fill' }))
    expect(dialog.getByRole('button', { name: 'common.operation.confirm' })).toBeEnabled()
    expect(checkReferences).not.toHaveBeenCalled()
  })

  it('blocks deletion when a permitted reference check fails and retries the current agent', async () => {
    const user = userEvent.setup()
    checkReferences.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({
      data: [],
      agent_app_references: [
        { agent_id: 'parent', app_id: 'parent-app', app_name: 'Calling Agent' },
      ],
    })
    renderList([createAgent()])
    await user.click(screen.getByRole('button', { name: /roster.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: 'common.operation.delete' }))
    const dialog = within(await screen.findByRole('alertdialog'))
    await user.click(dialog.getByRole('button', { name: 'common.operation.fill' }))
    expect(dialog.getByRole('button', { name: 'common.operation.confirm' })).toBeDisabled()
    await user.click(await dialog.findByRole('button', { name: 'common.operation.retry' }))
    expect(await dialog.findByText('Calling Agent')).toBeInTheDocument()
    expect(dialog.getByRole('button', { name: 'common.operation.confirm' })).toBeEnabled()
    expect(checkReferences).toHaveBeenCalledTimes(2)
    expect(checkReferences).toHaveBeenLastCalledWith({ params: { agent_id: 'agent-1' } })
  })

  it('announces zero workflow references without exposing an inactive button', () => {
    renderList([createAgent()])

    const card = screen.getByRole('listitem', { name: 'Research Agent' })
    expect(within(card).getByText(/^agentRoster\.roster\.references\.trigger/)).toBeInTheDocument()
    expect(
      within(card).queryByRole('button', { name: /agentRoster\.roster\.references\.trigger/ }),
    ).not.toBeInTheDocument()
  })

  it('opens the same duplicate action from the card context menu', async () => {
    const user = userEvent.setup()
    renderList([createAgent()])

    const cardLink = screen.getByRole('link', { name: 'Research Agent' })
    await user.pointer({ target: cardLink, keys: '[MouseRight]' })
    await user.click(await screen.findByRole('menuitem', { name: /common\.operation\.duplicate/ }))

    expect(
      await screen.findByRole('dialog', { name: 'agentRoster.roster.duplicateDialog.title' }),
    ).toBeInTheDocument()
  })

  it('keeps the more button outside the card context menu trigger', async () => {
    const user = userEvent.setup()
    renderList([createAgent()])

    await user.pointer({
      target: screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }),
      keys: '[MouseRight]',
    })

    expect(
      screen.queryByRole('menuitem', { name: /common\.operation\.duplicate/ }),
    ).not.toBeInTheDocument()
  })

  it.each(['dropdown', 'context'])(
    'exports the Agent App package from the %s menu with the backing App id',
    async (menu) => {
      const user = userEvent.setup()
      renderList([createAgent()])

      if (menu === 'context')
        await user.pointer({
          target: screen.getByRole('link', { name: 'Research Agent' }),
          keys: '[MouseRight]',
        })
      else
        await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
      await user.click(screen.getByRole('menuitem', { name: 'agentV2.exportAgent' }))

      expect(exportAppDslMock).toHaveBeenCalledWith({
        format: 'ifpkg',
        appId: 'app-1',
        appName: 'Research Agent',
      })
    },
  )

  it('disables export while an Agent App package export is pending', async () => {
    const user = userEvent.setup()
    exportAppDslState.isExporting = true
    renderList([createAgent()])

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))

    expect(screen.getByRole('menuitem', { name: 'agentV2.exportAgent' })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
  })

  it('uses the latest cached agent detail when opening the duplicate dialog', async () => {
    const user = userEvent.setup()
    const { queryClient } = renderList([
      createAgent({
        description: null,
      }),
    ])
    queryClient.setQueryData(
      consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
      createAgentFixture({
        name: 'Research Agent',
        description: 'Summarize new market updates.',
        role: 'Market Researcher',
      }),
    )

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: /common\.operation\.duplicate/ }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.duplicateDialog.title',
    })
    expect(
      within(dialog).getByRole('textbox', { name: /agentRoster\.roster\.createForm\.nameLabel/ }),
    ).toHaveValue('Research Agent copy')
    expect(
      within(dialog).getByRole('textbox', {
        name: /agentRoster\.roster\.createForm\.descriptionLabel/,
      }),
    ).toHaveValue('Summarize new market updates.')
    expect(
      within(dialog).getByRole('textbox', { name: /agentRoster\.roster\.createForm\.roleLabel/ }),
    ).toHaveValue('Market Researcher')
  })

  it('duplicates an agent with the generated copy name by default', async () => {
    const user = userEvent.setup()
    renderList([createAgent()])

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: /common\.operation\.duplicate/ }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.duplicateDialog.title',
    })
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.duplicate' }))

    expect(duplicateAgentMutationFn).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
      },
      body: {
        name: 'Research Agent copy',
        description: 'Find and summarize market materials.',
        role: 'Research Assistant',
        icon: '🧸',
        icon_background: '#F5F3FF',
        icon_type: 'emoji',
      },
    })
  })

  it('duplicates an agent with the dialog name, role, and description when provided', async () => {
    const user = userEvent.setup()
    renderList([createAgent()])

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: /common\.operation\.duplicate/ }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.duplicateDialog.title',
    })
    const nameInput = within(dialog).getByRole('textbox', {
      name: /agentRoster\.roster\.createForm\.nameLabel/,
    })
    const roleInput = within(dialog).getByRole('textbox', {
      name: /agentRoster\.roster\.createForm\.roleLabel/,
    })
    const descriptionInput = within(dialog).getByRole('textbox', {
      name: /agentRoster\.roster\.createForm\.descriptionLabel/,
    })
    await user.clear(nameInput)
    await user.type(nameInput, ' Market Agent ')
    await user.clear(roleInput)
    await user.type(roleInput, ' Market Analyst ')
    await user.clear(descriptionInput)
    await user.type(descriptionInput, ' Copied for market research ')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.duplicate' }))

    expect(duplicateAgentMutationFn).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
      },
      body: {
        name: 'Market Agent',
        description: 'Copied for market research',
        role: 'Market Analyst',
        icon: '🧸',
        icon_background: '#F5F3FF',
        icon_type: 'emoji',
      },
    })
  })

  it('duplicates an agent with an empty role when the role is cleared', async () => {
    const user = userEvent.setup()
    renderList([createAgent()])

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: /common\.operation\.duplicate/ }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.duplicateDialog.title',
    })
    await user.clear(
      within(dialog).getByRole('textbox', { name: /agentRoster\.roster\.createForm\.roleLabel/ }),
    )
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.duplicate' }))

    expect(duplicateAgentMutationFn).toHaveBeenCalledWith({
      params: {
        agent_id: 'agent-1',
      },
      body: {
        name: 'Research Agent copy',
        description: 'Find and summarize market materials.',
        role: '',
        icon: '🧸',
        icon_background: '#F5F3FF',
        icon_type: 'emoji',
      },
    })
  })

  it('resets the edit form draft when reopening after canceling unsaved changes', async () => {
    const user = userEvent.setup()
    renderList([createAgent()])

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: /agentRoster\.roster\.editInfo/ }))

    const dialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.editDialog.title',
    })
    const nameInput = within(dialog).getByRole('textbox', {
      name: 'agentRoster.roster.createForm.nameLabel',
    })
    await user.clear(nameInput)
    await user.type(nameInput, 'Draft Name')
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.cancel' }))

    await waitFor(() => {
      expect(
        screen.queryByRole('dialog', { name: 'agentRoster.roster.editDialog.title' }),
      ).not.toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ })).toHaveFocus()

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: /agentRoster\.roster\.editInfo/ }))

    const reopenedDialog = await screen.findByRole('dialog', {
      name: 'agentRoster.roster.editDialog.title',
    })
    expect(
      within(reopenedDialog).getByRole('textbox', {
        name: 'agentRoster.roster.createForm.nameLabel',
      }),
    ).toHaveValue('Research Agent')
    expect(
      within(reopenedDialog).getByRole('textbox', {
        name: /agentRoster\.roster\.createForm\.roleLabel/,
      }),
    ).toHaveValue('Research Assistant')
    expect(
      within(reopenedDialog).getByRole('button', { name: 'common.operation.save' }),
    ).toBeDisabled()
  })

  it('explains preview-only access through the card without navigating', async () => {
    const user = userEvent.setup()
    workspacePermissions.canCreate = false
    renderList([createAgent({ permission_keys: [AgentPermission.Preview] })])

    const card = screen.getByRole('listitem', { name: 'Research Agent' })
    const entry = within(card).getByRole('button', { name: 'Research Agent' })
    expect(within(card).queryByRole('link', { name: 'Research Agent' })).not.toBeInTheDocument()
    expect(entry).toHaveAccessibleDescription(
      'agentRoster.roster.usageStatus.draft Find and summarize market materials.',
    )

    await user.tab()
    expect(entry).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(toast.warning).toHaveBeenCalledWith('app.noAccessResourcePermission')

    await user.click(entry)
    expect(toast.warning).toHaveBeenCalledTimes(2)
  })

  it('links viewers to access points and hides mutation menus including the context menu', async () => {
    const user = userEvent.setup()
    workspacePermissions.canCreate = false
    renderList([
      createAgent({ permission_keys: [AgentPermission.Preview, AgentPermission.AccessPointView] }),
    ])
    const link = screen.getByRole('link', { name: 'Research Agent' })
    expect(link).toHaveAttribute('href', '/agents/agent-1/access')
    expect(screen.queryByRole('button', { name: /roster.moreActions/ })).not.toBeInTheDocument()
    await user.pointer({ target: link, keys: '[MouseRight]' })
    expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  })

  it('allows duplication with workspace create permission without granting resource edits', async () => {
    const user = userEvent.setup()
    renderList([
      createAgent({ permission_keys: [AgentPermission.Preview, AgentPermission.AccessPointView] }),
    ])
    await user.click(screen.getByRole('button', { name: /roster.moreActions/ }))
    expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
      'common.operation.duplicate',
    ])
  })
})
