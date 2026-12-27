import type { AgentAppDetailWithSite } from '@dify/contracts/api/console/agent/types.gen'
import { act, render as renderWithoutRouter, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AgentPermission } from '@/features/agent-v2/acl'
import {
  difyRosterInfiniteOptions,
  parseDifyRosterUrlQuery,
} from '@/features/agent-v2/roster/queries'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { AgentDetailSection, AgentDetailTop } from '../navigation'

const testNavigation = createTestNavigation({ url: '/agents/agent-1/configure' })
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)

const mocks = vi.hoisted(() => ({
  apiAccess: vi.fn(),
  deleteAgent: vi.fn(),
  exportAppDsl: vi.fn(),
  logSources: vi.fn(),
  referencingWorkflows: vi.fn(),
  evaluation: { evaluation_enabled: true, evaluation_upgrade_available: false },
  queryData: undefined as ReturnType<typeof createAgentFixture> | undefined,
}))

vi.mock('@/features/agent-v2/permissions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/agent-v2/permissions')>()),
  useCanCreateAgents: () => true,
}))
vi.mock('@/app/components/app/use-export-app-dsl', () => ({
  useExportAppDsl: () => ({
    exportAppDsl: mocks.exportAppDsl,
    isExporting: false,
  }),
}))

vi.mock('@/app/components/app-sidebar/nav-link', () => ({
  default: ({
    disabled,
    href,
    name,
    onBlur,
    onFocus,
    onPointerEnter,
    onPointerLeave,
  }: {
    disabled?: boolean
    href: string
    name: string
    onBlur?: () => void
    onFocus?: () => void
    onPointerEnter?: () => void
    onPointerLeave?: () => void
  }) =>
    disabled ? (
      <button disabled>{name}</button>
    ) : (
      <a
        href={href}
        onBlur={onBlur}
        onFocus={onFocus}
        onPointerEnter={onPointerEnter}
        onPointerLeave={onPointerLeave}
      >
        {name}
      </a>
    ),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.apiAccess.get': mocks.apiAccess,
      'agent.byAgentId.delete': mocks.deleteAgent,
      'agent.byAgentId.logSources.get': mocks.logSources,
      'agent.byAgentId.referencingWorkflows.get': mocks.referencingWorkflows,
      'agent.byAgentId.get': async () => mocks.queryData,
    }),
  }
})

const createAgent = (overrides: Partial<AgentAppDetailWithSite> = {}) =>
  createAgentFixture({
    permission_keys: Object.values(AgentPermission),
    app_id: 'app-1',
    description: 'Find and summarize market materials.',
    enable_api: true,
    enable_site: true,
    icon: '🧪',
    icon_background: '#E0F2FE',
    icon_type: 'emoji',
    id: 'agent-1',
    icon_url: null,
    mode: 'agent',
    name: 'Research Agent',
    role: 'Research Assistant',
    ...overrides,
  })

function renderAgentDetailSection(expand = true) {
  const { queryClient, wrapper } = createConsoleQueryWrapper({
    systemFeatures: { rbac_enabled: true },
    features: mocks.evaluation,
  })
  queryClient.setQueryData(
    consoleQuery.agent.byAgentId.get.queryKey({ input: { params: { agent_id: 'agent-1' } } }),
    mocks.queryData,
  )
  return render(<AgentDetailSection expand={expand} />, { wrapper })
}

describe('AgentDetailSection', () => {
  beforeEach(() => {
    vi.spyOn(HTMLImageElement.prototype, 'complete', 'get').mockReturnValue(true)
    vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(32)
    vi.clearAllMocks()
    mocks.apiAccess.mockResolvedValue({
      access_ready: true,
      enabled: false,
      service_api_base_url: 'https://api.example.com/v1',
    })
    mocks.deleteAgent.mockResolvedValue({})
    mocks.exportAppDsl.mockResolvedValue(undefined)
    mocks.logSources.mockResolvedValue({ groups: [] })
    mocks.referencingWorkflows.mockResolvedValue({
      data: [],
      agent_app_references: [
        { agent_id: 'parent', app_id: 'parent-app', app_name: 'Calling Agent' },
      ],
    })
    mocks.queryData = createAgent()
    mocks.evaluation = { evaluation_enabled: true, evaluation_upgrade_available: false }
  })

  afterEach(() => vi.restoreAllMocks())

  it('renders the current agent avatar, name, and role', () => {
    renderAgentDetailSection()
    expect(screen.getByText('Research Agent')).toBeInTheDocument()
    expect(screen.getByText('Research Assistant')).toBeInTheDocument()
    expect(screen.queryByText('agent')).not.toBeInTheDocument()
    expect(screen.queryByText('agentV2.agentDetail.title')).not.toBeInTheDocument()
    expect(screen.getByText('🧪')).toBeInTheDocument()
  })

  it('renders an uploaded sidebar avatar using its signed URL', () => {
    mocks.queryData = createAgent({
      icon_type: 'image',
      icon: 'uploaded-file-id',
      icon_url: 'https://files.example.com/avatar.png?sign=signature',
    })
    const { container } = renderAgentDetailSection()

    expect(container.querySelector('img')).toHaveAttribute(
      'src',
      'https://files.example.com/avatar.png?sign=signature',
    )
  })

  it('preserves an external sidebar avatar when icon_url is null', () => {
    mocks.queryData = createAgent({
      icon_type: 'link',
      icon: 'https://example.com/avatar.png',
      icon_url: null,
    })
    const { container } = renderAgentDetailSection()

    expect(container.querySelector('img')).toHaveAttribute('src', 'https://example.com/avatar.png')
  })

  it('shows a fallback without exposing the file ID when the signed URL is missing', () => {
    mocks.queryData = createAgent({
      icon_type: 'image',
      icon: 'uploaded-file-id',
      icon_url: null,
    })
    const { container } = renderAgentDetailSection()

    expect(container.querySelector('img')).not.toBeInTheDocument()
    expect(screen.queryByText('uploaded-file-id')).not.toBeInTheDocument()
    expect(screen.getByText('🤖')).toBeInTheDocument()
  })

  it.each([null, '', '   '])(
    'omits an empty role while keeping the agent accessible (%s)',
    (role) => {
      mocks.queryData = createAgent({ role })
      renderAgentDetailSection()

      expect(screen.getByText('Research Agent')).toBeInTheDocument()
      expect(screen.queryByText('Research Assistant')).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /Research Agent/ })).toBeInTheDocument()
    },
  )

  it('exports the Agent App package from the detail action menu', async () => {
    const user = userEvent.setup()
    renderAgentDetailSection()

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: 'agentV2.exportAgent' }))

    expect(mocks.exportAppDsl).toHaveBeenCalledWith({
      format: 'ifpkg',
      appId: 'app-1',
      appName: 'Research Agent',
    })
  })

  it('keeps confirmation open while deleting and returns to the roster only after success', async () => {
    const user = userEvent.setup()
    const pending = createDeferred<void>()
    mocks.deleteAgent.mockReturnValueOnce(pending.promise)
    renderAgentDetailSection()

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: 'common.operation.delete' }))

    const dialog = await screen.findByRole('alertdialog', {
      name: /agentRoster\.roster\.deleteDialog\.title/,
    })
    expect(await within(dialog).findByText('Calling Agent')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.fill' }))
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))

    await waitFor(() => expect(mocks.deleteAgent).toHaveBeenCalledOnce())
    await user.keyboard('{Escape}')
    expect(dialog).toBeInTheDocument()
    expect(testNavigation.router.replace).not.toHaveBeenCalled()
    await act(async () => pending.resolve())
    await waitFor(() => {
      expect(testNavigation.router.replace).toHaveBeenCalledWith('/agents')
    })
    expect(mocks.deleteAgent).toHaveBeenCalledExactlyOnceWith({
      params: {
        agent_id: 'agent-1',
      },
    })
  })

  it('keeps the current agent open when deletion fails', async () => {
    const user = userEvent.setup()
    mocks.deleteAgent.mockRejectedValue(
      createHttpError(new Response(null, { status: 400 }), {
        code: 'agent_not_found_error',
        message: 'Server says why',
      }),
    )
    renderAgentDetailSection()

    await user.click(screen.getByRole('button', { name: /agentRoster\.roster\.moreActions/ }))
    await user.click(screen.getByRole('menuitem', { name: 'common.operation.delete' }))

    const dialog = await screen.findByRole('alertdialog', {
      name: /agentRoster\.roster\.deleteDialog\.title/,
    })
    expect(await within(dialog).findByText('Calling Agent')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.fill' }))
    await user.click(within(dialog).getByRole('button', { name: 'common.operation.confirm' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent(
      'requestErrors.code.agent_not_found_error',
    )
    expect(testNavigation.router.replace).not.toHaveBeenCalled()
    expect(dialog).toBeInTheDocument()
  })

  it('does not render more actions in collapsed sidebar mode', () => {
    renderAgentDetailSection(false)

    expect(
      screen.queryByRole('button', { name: /agentRoster\.roster\.moreActions/ }),
    ).not.toBeInTheDocument()
  })

  it('links published Agents with test-and-run access to evaluation', () => {
    renderAgentDetailSection()

    expect(
      screen.getByRole('link', { name: 'agentV2.agentDetail.sections.evaluation' }),
    ).toHaveAttribute('href', '/agents/agent-1/evaluation')
  })

  it('links unpublished Agents with test-and-run access to evaluation so they can preview the page', () => {
    mocks.queryData = createAgent({ access_ready: false })
    renderAgentDetailSection()

    expect(
      screen.getByRole('link', { name: 'agentV2.agentDetail.sections.evaluation' }),
    ).toHaveAttribute('href', '/agents/agent-1/evaluation')
    expect(
      screen.queryByRole('button', { name: 'agentV2.agentDetail.sections.evaluation' }),
    ).not.toBeInTheDocument()
  })

  it('hides evaluation without test-and-run permission', () => {
    mocks.queryData = createAgent({ permission_keys: [AgentPermission.Preview] })
    renderAgentDetailSection()

    expect(screen.queryByText('agentV2.agentDetail.sections.evaluation')).not.toBeInTheDocument()
  })

  it('links evaluation when the workspace can upgrade into it so it can preview the page', async () => {
    mocks.evaluation = { evaluation_enabled: false, evaluation_upgrade_available: true }

    renderAgentDetailSection()

    expect(
      await screen.findByRole('link', { name: 'agentV2.agentDetail.sections.evaluation' }),
    ).toHaveAttribute('href', '/agents/agent-1/evaluation')
  })

  it('hides evaluation when the workspace cannot use or upgrade into it', () => {
    mocks.evaluation = { evaluation_enabled: false, evaluation_upgrade_available: false }

    renderAgentDetailSection()

    expect(screen.queryByText('agentV2.agentDetail.sections.evaluation')).not.toBeInTheDocument()
  })

  it('prefetches target section queries on sustained hover over an inactive detail nav item without prefetching the active item', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      renderAgentDetailSection()

      await user.hover(screen.getByRole('link', { name: 'agentV2.agentDetail.sections.configure' }))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })
      expect(mocks.apiAccess).not.toHaveBeenCalled()
      expect(mocks.logSources).not.toHaveBeenCalled()

      await user.hover(screen.getByRole('link', { name: 'agentV2.agentDetail.sections.access' }))
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })

      expect(mocks.apiAccess).toHaveBeenCalledWith({ params: { agent_id: 'agent-1' } })
      expect(mocks.referencingWorkflows).toHaveBeenCalledWith({ params: { agent_id: 'agent-1' } })
      expect(mocks.logSources).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows cached roster identity while detail loads without granting premature actions or links', () => {
    const { queryClient, wrapper } = createConsoleQueryWrapper({
      systemFeatures: { rbac_enabled: true },
      features: mocks.evaluation,
    })
    mocks.queryData = undefined
    queryClient.setQueryData(difyRosterInfiniteOptions(parseDifyRosterUrlQuery()).queryKey, {
      pageParams: [1],
      pages: [
        {
          data: [
            {
              ...createAgent(),
              active_config_is_published: false,
              is_starred: false,
              published_reference_count: 0,
            },
          ],
          has_more: false,
          limit: 30,
          page: 1,
          publication_counts: { drafts: 1, published: 0 },
          total: 1,
        },
      ],
    })
    render(<AgentDetailSection expand />, { wrapper })

    expect(screen.getByText('Research Agent')).toBeInTheDocument()
    expect(screen.getByText('Research Assistant')).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: /agentRoster\.roster\.moreActions/ }),
    ).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /agentDetail\.sections/ })).not.toBeInTheDocument()
  })

  it('renders an identity skeleton instead of fallback Agent copy on cold load without roster cache', () => {
    const { wrapper } = createConsoleQueryWrapper({
      systemFeatures: { rbac_enabled: true },
      features: mocks.evaluation,
    })
    mocks.queryData = undefined
    const { container } = render(<AgentDetailSection expand />, { wrapper })

    expect(container.querySelectorAll('[data-dify-skeleton]').length).toBeGreaterThanOrEqual(2)
    expect(screen.queryByText('agentV2.agentDetail.title')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /agentDetail\.sections/ })).not.toBeInTheDocument()
  })

  it('does not prefetch log sources on monitoring hover without log-manage permission', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      mocks.queryData = createAgent({
        permission_keys: [AgentPermission.Preview, AgentPermission.Monitor],
      })
      renderAgentDetailSection()

      await user.hover(
        screen.getByRole('link', { name: 'agentV2.agentDetail.sections.monitoring' }),
      )
      await act(async () => {
        await vi.advanceTimersByTimeAsync(200)
      })

      expect(mocks.logSources).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('AgentDetailTop', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('returns to the agent list', () => {
    render(<AgentDetailTop expand onToggle={vi.fn()} />)

    expect(screen.getByRole('link', { name: 'agentRoster.roster.title' })).toHaveAttribute(
      'href',
      '/agents',
    )
  })
})
