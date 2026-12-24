import type { AgentDifyctlPatResponse } from '@dify/contracts/api/console/agent/types.gen'
import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createQueryClientWrapper } from '@/test/console/query-client'
import { AgentConfigApiContextProvider } from '../../config-context'
import { AgentOrchestrateReadOnlyContext } from '../../read-only-context'
import { AgentDifyctlPatCard } from '../index'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

const mocks = vi.hoisted(() => ({
  getDifyctlPat: vi.fn<() => Promise<AgentDifyctlPatResponse>>(),
  postDifyctlPat: vi.fn<() => Promise<AgentDifyctlPatResponse>>(),
  deleteDifyctlPat: vi.fn<() => Promise<AgentDifyctlPatResponse>>(),
}))

vi.mock('@/hooks/use-format-time-from-now', () => ({
  useFormatTimeFromNow: () => ({
    formatTimeFromNow: (value: number) => `relative-${value}`,
  }),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'agent.byAgentId.difyctlPat.get': mocks.getDifyctlPat,
      'agent.byAgentId.difyctlPat.post': mocks.postDifyctlPat,
      'agent.byAgentId.difyctlPat.delete': mocks.deleteDifyctlPat,
    }),
  }
})

function renderCard({
  agentId = 'agent-1',
  readOnly = false,
  queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  }),
}: {
  agentId?: string
  readOnly?: boolean
  queryClient?: QueryClient
} = {}) {
  const Wrapper = createQueryClientWrapper(queryClient)
  return render(
    <Wrapper>
      <AgentOrchestrateReadOnlyContext value={readOnly}>
        <AgentConfigApiContextProvider value={{ agentId, draftType: 'draft' }}>
          <AgentDifyctlPatCard />
        </AgentConfigApiContextProvider>
      </AgentOrchestrateReadOnlyContext>
    </Wrapper>,
  )
}

describe('AgentDifyctlPatCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('silently renders nothing when the endpoint returns 404 during rolling upgrades', async () => {
    mocks.getDifyctlPat.mockRejectedValueOnce(createHttpError(new Response(null, { status: 404 })))
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: { retry: false },
        mutations: { retry: false },
      },
    })
    const queryKey = consoleQuery.agent.byAgentId.difyctlPat.get.queryKey({
      input: { params: { agent_id: 'agent-1' } },
    })

    const { container } = renderCard({ queryClient })

    await waitFor(() => {
      expect(queryClient.getQueryState(queryKey)?.status).toBe('error')
    })
    expect(mocks.getDifyctlPat).toHaveBeenCalledTimes(1)
    expect(queryClient.getQueryCache().find({ queryKey, exact: true })?.meta).toEqual({
      errorToast: false,
    })
    expect(container).toBeEmptyDOMElement()
  })

  it('renders disabled state and enables via POST mutation', async () => {
    const user = userEvent.setup()
    mocks.getDifyctlPat.mockResolvedValueOnce({ enabled: false })
    mocks.postDifyctlPat.mockResolvedValueOnce({
      enabled: true,
      status: 'active',
      secret_last_four: 'abcd',
      last_used_at: null,
      is_owner: true,
      issuer_name: 'Alice',
    })

    renderCard()

    const enableButton = await screen.findByRole('button', {
      name: /agentDetail\.configure\.difyctl\.actions\.enable/,
    })
    expect(screen.getByText(/agentDetail\.configure\.difyctl\.description/)).toBeInTheDocument()

    await user.click(enableButton)

    await waitFor(() => {
      expect(mocks.postDifyctlPat).toHaveBeenCalledTimes(1)
    })
    expect(await screen.findByText('Alice')).toBeInTheDocument()
    expect(screen.getByText('••••abcd')).toBeInTheDocument()
    expect(
      screen.getByText(/agentDetail\.configure\.difyctl\.fields\.neverUsed/),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('link', {
        name: /agentDetail\.configure\.difyctl\.actions\.editPermissions/,
      }),
    ).toHaveAttribute('href', '/account#personal-access-tokens-heading')
  })

  it.each([
    ['active', 'agentDetail.configure.difyctl.status.active'],
    ['access_issue', 'agentDetail.configure.difyctl.status.accessIssue'],
    ['revoked', 'agentDetail.configure.difyctl.status.revoked'],
  ] as const)('renders enabled metadata and %s status badge', async (status, expectedKey) => {
    const usedAt = '2026-12-08T01:02:03Z'
    mocks.getDifyctlPat.mockResolvedValueOnce({
      enabled: true,
      status,
      secret_last_four: '9876',
      last_used_at: usedAt,
      is_owner: true,
      issuer_name: 'Bob',
    })

    renderCard()

    expect(await screen.findByText(new RegExp(expectedKey))).toBeInTheDocument()
    expect(screen.getByText('Bob')).toBeInTheDocument()
    expect(screen.getByText('••••9876')).toBeInTheDocument()
    expect(screen.getByText(`relative-${Date.parse(usedAt)}`)).toBeInTheDocument()
  })

  it('hides Edit Permissions when current operator is not the PAT owner while keeping Reissue and Disable', async () => {
    const user = userEvent.setup()
    mocks.getDifyctlPat.mockResolvedValueOnce({
      enabled: true,
      status: 'active',
      secret_last_four: '1234',
      last_used_at: null,
      is_owner: false,
      issuer_name: 'Original Issuer',
    })
    mocks.postDifyctlPat.mockResolvedValueOnce({
      enabled: true,
      status: 'active',
      secret_last_four: '5678',
      last_used_at: null,
      is_owner: true,
      issuer_name: 'New Owner',
    })
    mocks.deleteDifyctlPat.mockResolvedValueOnce({ enabled: false })

    renderCard()

    expect(await screen.findByText('Original Issuer')).toBeInTheDocument()
    expect(
      screen.queryByRole('link', {
        name: /agentDetail\.configure\.difyctl\.actions\.editPermissions/,
      }),
    ).not.toBeInTheDocument()

    await user.click(
      screen.getByRole('button', {
        name: /agentDetail\.configure\.difyctl\.actions\.reissue/,
      }),
    )

    expect(await screen.findByText('New Owner')).toBeInTheDocument()
    expect(screen.getByText('••••5678')).toBeInTheDocument()
    expect(
      screen.getByRole('link', {
        name: /agentDetail\.configure\.difyctl\.actions\.editPermissions/,
      }),
    ).toBeInTheDocument()

    await user.click(
      screen.getByRole('button', {
        name: /agentDetail\.configure\.difyctl\.actions\.disable/,
      }),
    )

    expect(
      await screen.findByRole('button', {
        name: /agentDetail\.configure\.difyctl\.actions\.enable/,
      }),
    ).toBeInTheDocument()
    expect(mocks.deleteDifyctlPat).toHaveBeenCalledTimes(1)
  })

  it('hides interactive actions when readOnly is true', async () => {
    mocks.getDifyctlPat.mockResolvedValueOnce({
      enabled: true,
      status: 'active',
      secret_last_four: '4321',
      last_used_at: null,
      is_owner: true,
      issuer_name: 'Alice',
    })

    renderCard({ readOnly: true })

    expect(await screen.findByText('Alice')).toBeInTheDocument()
    expect(
      screen.queryByRole('link', {
        name: /agentDetail\.configure\.difyctl\.actions\.editPermissions/,
      }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: /agentDetail\.configure\.difyctl\.actions\.reissue/,
      }),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByRole('button', {
        name: /agentDetail\.configure\.difyctl\.actions\.disable/,
      }),
    ).not.toBeInTheDocument()
  })
})
