import { act, render as renderWithoutRouter, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AgentPermission } from '@/features/agent-v2/acl'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAgentFixture } from '@/test/fixtures/agent'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import { AgentDetailLayout } from '../layout'

const testNavigation = createTestNavigation()
const render = createRouterTestRenderer(renderWithoutRouter, testNavigation)

const detailRequest = vi.hoisted(() => vi.fn())
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.get': detailRequest,
    }),
  }
})

const detailKey = consoleQuery.agent.byAgentId.get.queryKey({
  input: { params: { agent_id: 'agent-1' } },
})

function setup(
  permissionKeys = createAgentFixture().permission_keys,
  rbacEnabled = true,
  deploymentEdition: 'COMMUNITY' | 'ENTERPRISE' | 'CLOUD' = 'ENTERPRISE',
) {
  const { wrapper, queryClient } = createConsoleQueryWrapper({
    systemFeatures: { rbac_enabled: rbacEnabled, deployment_edition: deploymentEdition },
  })
  queryClient.setQueryData(detailKey, createAgentFixture({ permission_keys: permissionKeys }))
  return { wrapper, queryClient }
}

const content = (
  <AgentDetailLayout agentId="agent-1">
    <div>Agent detail content</div>
  </AgentDetailLayout>
)

describe('AgentDetailLayout', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    testNavigation.navigate('/agents/agent-1/configure')
  })

  it.each(['configure', 'evaluation', 'access', 'logs', 'monitoring', 'access-config'])(
    'renders the authorized %s page and its document title',
    (section) => {
      testNavigation.navigate(`/agents/agent-1/${section}`)
      render(content, setup())
      expect(screen.getByText('Agent detail content')).toBeInTheDocument()
      expect(document.title).toContain(`agentV2.agentDetail.sections.${section} · Agent`)
    },
  )

  it.each(['configure', 'evaluation', 'logs', 'monitoring', 'access-config'])(
    'blocks direct navigation to %s for a viewer',
    async (section) => {
      testNavigation.navigate(`/agents/agent-1/${section}`)
      render(content, setup([AgentPermission.Preview, AgentPermission.AccessPointView]))
      expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
      await waitFor(() =>
        expect(testNavigation.router.replace).toHaveBeenCalledWith('/agents/agent-1/access'),
      )
    },
  )

  it('allows authorized users to preview evaluation for an unpublished Agent', () => {
    testNavigation.navigate('/agents/agent-1/evaluation')
    const { wrapper, queryClient } = setup()
    queryClient.setQueryData(detailKey, createAgentFixture({ access_ready: false }))
    render(content, { wrapper })

    expect(screen.getByText('Agent detail content')).toBeInTheDocument()
    expect(testNavigation.router.replace).not.toHaveBeenCalled()
  })

  it('unmounts protected content when resource permissions are revoked', async () => {
    const { wrapper, queryClient } = setup()
    render(content, { wrapper })
    act(() => {
      queryClient.setQueryData(detailKey, createAgentFixture({ permission_keys: [] }))
    })
    await waitFor(() => expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument())
    expect(testNavigation.router.replace).toHaveBeenCalledWith('/agents')
  })

  it('hides ACL management when RBAC is disabled', async () => {
    testNavigation.navigate('/agents/agent-1/access-config')
    render(content, setup(undefined, false))
    expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(testNavigation.router.replace).toHaveBeenCalledWith('/agents/agent-1/configure'),
    )
  })

  it('hides ACL management on Cloud even when RBAC is enabled', async () => {
    testNavigation.navigate('/agents/agent-1/access-config')
    render(content, setup(undefined, true, 'CLOUD'))
    expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
    await waitFor(() =>
      expect(testNavigation.router.replace).toHaveBeenCalledWith('/agents/agent-1/configure'),
    )
  })

  it('retries a failed access page request at the detail boundary', async () => {
    const user = userEvent.setup()
    testNavigation.navigate('/agents/agent-1/access')
    const { wrapper, queryClient } = setup()
    queryClient.removeQueries({ queryKey: detailKey })
    queryClient.setDefaultOptions({ queries: { retryDelay: 0 } })
    detailRequest.mockRejectedValue(new Error('Unavailable'))
    render(content, { wrapper })
    expect(await screen.findByRole('alert')).toHaveTextContent('agentRoster.roster.loadingError')
    expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
    detailRequest.mockResolvedValue(createAgentFixture())
    await user.click(screen.getByRole('button', { name: 'common.operation.retry' }))
    expect(await screen.findByText('Agent detail content')).toBeVisible()
    expect(detailRequest).toHaveBeenCalledTimes(5)
    expect(detailRequest).toHaveBeenLastCalledWith({ params: { agent_id: 'agent-1' } })
    expect(testNavigation.router.replace).not.toHaveBeenCalled()
  })

  it('renders the isomorphic configure skeleton without a spinner while agent details load', () => {
    testNavigation.navigate('/agents/agent-1/configure')
    const { wrapper, queryClient } = setup()
    queryClient.removeQueries({ queryKey: detailKey })
    detailRequest.mockReturnValueOnce(new Promise(() => {}))
    render(content, { wrapper })

    expect(
      screen.getByRole('region', { name: 'agentV2.agentDetail.sections.configure' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('status', { name: 'common.loading' })).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
  })

  it('renders a calm surface placeholder without a spinner for surface-wrapped sections while loading', () => {
    testNavigation.navigate('/agents/agent-1/monitoring')
    const { wrapper, queryClient } = setup()
    queryClient.removeQueries({ queryKey: detailKey })
    detailRequest.mockReturnValueOnce(new Promise(() => {}))
    render(content, { wrapper })

    expect(
      screen.getByRole('region', { name: 'agentV2.agentDetail.sections.monitoring' }),
    ).toBeInTheDocument()
    const status = screen.getByRole('status', { name: 'common.loading' })
    expect(status).toHaveClass('bg-transparent')
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
  })

  it('renders a frameless subtle placeholder for access-config while loading', () => {
    testNavigation.navigate('/agents/agent-1/access-config')
    const { wrapper, queryClient } = setup()
    queryClient.removeQueries({ queryKey: detailKey })
    detailRequest.mockReturnValueOnce(new Promise(() => {}))
    render(content, { wrapper })

    expect(
      screen.queryByRole('region', { name: 'agentV2.agentDetail.sections.access-config' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('status', { name: 'common.loading' })).toHaveClass(
      'bg-background-default-subtle',
    )
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('redirects a missing agent to the roster', async () => {
    const { wrapper, queryClient } = setup()
    queryClient.removeQueries({ queryKey: detailKey })
    detailRequest.mockRejectedValueOnce(createHttpError(new Response(null, { status: 404 })))
    render(content, { wrapper })
    await waitFor(() => expect(testNavigation.router.replace).toHaveBeenCalledWith('/agents'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText('Agent detail content')).not.toBeInTheDocument()
  })
})
