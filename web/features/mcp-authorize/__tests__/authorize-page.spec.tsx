import type {
  ConsentSection,
  GrantScope,
  McpAuthorizationResponse,
  Reach,
} from '@dify/contracts/api/console/mcp/types.gen'
import type { consoleClient } from '@/service/console'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { resolvePostLoginRedirect } from '@/app/(auth)/signin/_utils/post-login-redirect'
import { toast } from '@/app/notifications'
import { createErrorToastCaches } from '@/app/query-error-toast'
import enKnowledgeSpace from '@/i18n/locales/en-US/knowledge-space.json'
import { createHttpError } from '@/service/http-error'
import { createConsoleQueryClient, renderWithConsoleQuery } from '@/test/console/query-data'
import { McpAuthorizePage } from '../authorize-page'

const api = vi.hoisted(() => ({
  describe: vi.fn<typeof consoleClient.mcp.authorize.get>(),
  decide: vi.fn<typeof consoleClient.mcp.authorize.post>(),
  spaces: vi.fn<typeof consoleClient.knowledgeFs.spaces.get>(),
  workspaces: vi.fn<typeof consoleClient.workspaces.get>(),
  switchWorkspace: vi.fn<typeof consoleClient.workspaces.switch.post>(),
  assign: vi.fn(),
  reload: vi.fn(),
  searchParams: new URLSearchParams(),
}))

vi.mock('react-i18next', async (importOriginal) => {
  const { createReactI18nextMock } = await import('@/test/i18n-mock')
  const withNamespace = (namespace: string, strings: Record<string, string>) =>
    Object.fromEntries(
      Object.entries(strings).map(([key, value]) => [`${namespace}.${key}`, value]),
    )
  return {
    ...(await importOriginal<typeof import('react-i18next')>()),
    ...createReactI18nextMock({
      ...withNamespace(
        'knowledgeSpace',
        (await import('@/i18n/locales/en-US/knowledge-space.json')).default,
      ),
      ...withNamespace('oauth', (await import('@/i18n/locales/en-US/oauth.json')).default),
      ...withNamespace('login', (await import('@/i18n/locales/en-US/login.json')).default),
    }),
  }
})
vi.mock('@/next/navigation', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/next/navigation')>()),
  useSearchParams: () => api.searchParams,
}))
vi.mock('@/app/notifications', () => ({ toast: { error: vi.fn() } }))
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'mcp.authorize.get': api.describe,
      'mcp.authorize.post': api.decide,
      'knowledgeFs.spaces.get': api.spaces,
      'workspaces.get': api.workspaces,
      'workspaces.switch.post': api.switchWorkspace,
    }),
  }
})

type SpaceListItem = Awaited<
  ReturnType<typeof consoleClient.knowledgeFs.spaces.get>
>['data'][number]

const space = (id: string, name: string): SpaceListItem => ({
  control_space_id: id,
  created_at: '2026-07-15T00:00:00Z',
  knowledge_space_id: id,
  linked_apps: 0,
  owner_account_id: 'account-1',
  permission_keys: ['knowledge_space_read'],
  resource_version: 1,
  state: 'active',
  technical_status: 'available',
  technical_summary: {
    description: null,
    document_count: 0,
    icon: null,
    knowledge_space_id: id,
    name,
    revision: 1,
    slug: id,
  },
  updated_at: '2026-07-18T00:00:00Z',
  visibility: 'only_me',
})

const CLAUDE_CODE = { kind: 'dcr', name: 'Claude Code', redirect_host: '127.0.0.1:33418' } as const

const describedWith = ({
  path,
  name = 'Dify',
  reaches,
  scopes,
  sections,
}: {
  path: string
  name?: string
  reaches: Reach[]
  scopes: GrantScope[]
  sections: ConsentSection[]
}): McpAuthorizationResponse => ({
  resource: { path, name, scopes },
  form: { reaches, sections },
  client: CLAUDE_CODE,
  scopes: scopes.slice(0, 1),
  workspace: { id: 'tenant-1', name: 'Acme' },
  sections: Object.fromEntries(
    sections.map((section) => [
      section,
      { agent_access_enabled: true, blocked_knowledge_base_ids: ['kb-board'] },
    ]),
  ),
})

const describedOpenapi = describedWith({
  path: '/openapi/v1/mcp',
  reaches: ['workspace', 'all'],
  scopes: ['openapi:read', 'openapi:write'],
  sections: [],
})

const describedKnowledge = (
  knowledgeBases = { agent_access_enabled: true, blocked_knowledge_base_ids: ['kb-board'] },
  client: McpAuthorizationResponse['client'] = CLAUDE_CODE,
): McpAuthorizationResponse => ({
  ...describedWith({
    path: '/openapi/v1/mcp/knowledge',
    name: 'Dify Knowledge',
    reaches: ['workspace'],
    scopes: ['knowledge:read'],
    sections: ['knowledge_bases'],
  }),
  client,
  sections: { knowledge_bases: knowledgeBases },
})

const REQUEST = {
  response_type: 'code',
  client_id: 'dfokc_client',
  redirect_uri: 'http://127.0.0.1:33418/callback',
  code_challenge: 'c'.repeat(43),
  code_challenge_method: 'S256',
  state: 'state-1',
  resource: 'https://api.dify.test/openapi/v1/mcp/knowledge',
}

beforeEach(() => {
  vi.clearAllMocks()
  sessionStorage.clear()
  api.searchParams = new URLSearchParams({ ...REQUEST, unrelated: 'ignored' })
  api.describe.mockResolvedValue(describedKnowledge())
  api.workspaces.mockResolvedValue({
    workspaces: [
      { id: 'tenant-1', name: 'Acme', current: true },
      { id: 'tenant-2', name: 'Globex', current: false },
    ],
  })
  api.spaces.mockResolvedValue({
    data: [space('kb-handbook', 'Handbook'), space('kb-board', 'Board')],
    has_more: false,
    limit: 100,
    page: 1,
  })
  vi.stubGlobal('location', {
    href: window.location.href,
    origin: window.location.origin,
    pathname: window.location.pathname,
    search: window.location.search,
    hash: window.location.hash,
    assign: api.assign,
    reload: api.reload,
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('McpAuthorizePage', () => {
  it('names the server, defaults to this workspace and read-only, and shows no picker for Dify', async () => {
    api.describe.mockResolvedValue(describedOpenapi)
    api.decide.mockResolvedValue({ redirect_to: 'http://127.0.0.1:33418/callback?code=abc' })
    renderWithConsoleQuery(<McpAuthorizePage />)
    expect(await screen.findByText(/Claude Code wants to use Dify/)).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: /current workspace/i })).toBeChecked()
    expect(screen.getByRole('radio', { name: /read-only/i })).toBeChecked()
    expect(screen.queryByText(/knowledge bases/i)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /allow/i }))
    expect(api.decide).toHaveBeenCalledWith(
      expect.objectContaining({
        body: expect.objectContaining({
          approve: true,
          reach: 'workspace',
          scopes: ['openapi:read'],
        }),
      }),
    )
  })

  it('sends every scope up to the chosen access, and the chosen reach', async () => {
    api.describe.mockResolvedValue(describedOpenapi)
    api.decide.mockResolvedValue({ redirect_to: 'http://127.0.0.1:33418/callback?code=abc' })
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)
    await user.click(await screen.findByRole('radio', { name: /read and write/i }))
    await user.click(screen.getByRole('radio', { name: /all your workspaces/i }))
    await user.click(screen.getByRole('button', { name: /allow/i }))
    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith({
        body: {
          ...REQUEST,
          approve: true,
          reach: 'all',
          scopes: ['openapi:read', 'openapi:write'],
          sections: {},
        },
      }),
    )
  })

  it.each([
    {
      reaches: ['workspace'],
      scopes: ['knowledge:read'],
      sections: [],
      reachChoice: false,
      accessChoice: false,
      picker: false,
    },
    {
      reaches: ['workspace', 'all'],
      scopes: ['knowledge:read'],
      sections: [],
      reachChoice: true,
      accessChoice: false,
      picker: false,
    },
    {
      reaches: ['workspace'],
      scopes: ['openapi:read', 'openapi:write'],
      sections: ['knowledge_bases'],
      reachChoice: false,
      accessChoice: true,
      picker: true,
    },
  ] satisfies {
    reaches: Reach[]
    scopes: GrantScope[]
    sections: ConsentSection[]
    reachChoice: boolean
    accessChoice: boolean
    picker: boolean
  }[])(
    'builds the page from the form alone: %o',
    async ({ reaches, scopes, sections, reachChoice, accessChoice, picker }) => {
      api.describe.mockResolvedValue(
        describedWith({ path: '/openapi/v1/mcp/any-new-server', reaches, scopes, sections }),
      )
      renderWithConsoleQuery(<McpAuthorizePage />)
      expect(await screen.findByRole('combobox', { name: /workspace/i })).toBeInTheDocument()
      expect(screen.queryByRole('radiogroup', { name: /reach/i }) !== null).toBe(reachChoice)
      expect(screen.queryByRole('radiogroup', { name: /access/i }) !== null).toBe(accessChoice)
      expect(screen.queryByText(/choose the knowledge bases/i) !== null).toBe(picker)
    },
  )

  it('saves the return URL when the signed-out visitor follows the sign-in link', async () => {
    api.describe.mockRejectedValue(createHttpError(new Response(null, { status: 401 })))
    renderWithConsoleQuery(<McpAuthorizePage />)
    const signIn = await screen.findByRole('link', { name: /sign in/i })
    expect(signIn.getAttribute('href')).toMatch(
      /^\/signin\?redirect_url=%2Faccount%2Fmcp%2Fauthorize%3F/,
    )
    await userEvent.click(signIn)
    expect(JSON.stringify(resolvePostLoginRedirect())).toContain('/account/mcp/authorize?')
  })

  it('approves the chosen knowledge bases and returns to the agent', async () => {
    api.decide.mockResolvedValue({
      redirect_to: 'http://127.0.0.1:33418/callback?code=abc&state=state-1',
    })
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)

    expect(await screen.findByText('Claude Code')).toBeInTheDocument()
    expect(api.describe).toHaveBeenCalledWith({ query: REQUEST })
    expect(screen.getByText(enKnowledgeSpace['agents.permissionRead'])).toBeInTheDocument()
    const allow = screen.getByRole('button', { name: /allow/i })
    expect(allow).toBeDisabled()
    expect(await screen.findByRole('checkbox', { name: /Board/ })).toHaveAttribute(
      'aria-disabled',
      'true',
    )

    await user.click(screen.getByRole('checkbox', { name: /Handbook/ }))
    await user.click(allow)

    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith({
        body: {
          ...REQUEST,
          approve: true,
          reach: 'workspace',
          scopes: ['knowledge:read'],
          sections: { knowledge_bases: { knowledge_base_ids: ['kb-handbook'] } },
        },
      }),
    )
    await waitFor(() =>
      expect(api.assign).toHaveBeenCalledWith(
        'http://127.0.0.1:33418/callback?code=abc&state=state-1',
      ),
    )
  })

  it('names the agent instead of a loopback port, and the site for a hosted agent', async () => {
    const view = renderWithConsoleQuery(<McpAuthorizePage />)
    expect(
      await screen.findByText(/Claude Code wants to use Dify Knowledge as you.*on this device/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/33418/)).not.toBeInTheDocument()
    view.unmount()

    api.describe.mockResolvedValue(
      describedKnowledge(undefined, {
        kind: 'cimd',
        name: 'Hosted Agent',
        redirect_host: 'agent.example',
      }),
    )
    renderWithConsoleQuery(<McpAuthorizePage />)
    expect(await screen.findByText(/return to agent\.example/)).toBeInTheDocument()
  })

  it('switches the workspace from the select and reloads', async () => {
    api.switchWorkspace.mockResolvedValue({ result: 'success', new_tenant: { id: 'tenant-2' } })
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)
    await user.click(await screen.findByRole('combobox', { name: /workspace/i }))
    await user.click(await screen.findByRole('option', { name: 'Globex' }))
    await waitFor(() =>
      expect(api.switchWorkspace).toHaveBeenCalledWith({ body: { tenant_id: 'tenant-2' } }),
    )
    await waitFor(() => expect(api.reload).toHaveBeenCalledTimes(1))
  })

  it('offers the workspace select under the current-workspace reach and hides it for all', async () => {
    api.describe.mockResolvedValue(describedOpenapi)
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)
    expect(await screen.findByRole('combobox', { name: /workspace/i })).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: /all your workspaces/i }))
    expect(screen.queryByRole('combobox', { name: /workspace/i })).not.toBeInTheDocument()
  })

  it('denies without granting anything', async () => {
    api.decide.mockResolvedValue({
      redirect_to: 'http://127.0.0.1:33418/callback?error=access_denied',
    })
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)

    await user.click(await screen.findByRole('button', { name: /cancel/i }))

    await waitFor(() =>
      expect(api.decide).toHaveBeenCalledWith({ body: { ...REQUEST, approve: false } }),
    )
  })

  it('takes one decision: nothing can be sent again while the browser returns to the agent', async () => {
    api.decide.mockResolvedValue({
      redirect_to: 'http://127.0.0.1:33418/callback?error=access_denied',
    })
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)

    await user.click(await screen.findByRole('checkbox', { name: /Handbook/ }))
    const deny = screen.getByRole('button', { name: /cancel/i })
    await user.click(deny)
    await waitFor(() => expect(api.assign).toHaveBeenCalledTimes(1))

    // The request was answered; this page only waits for the navigation.
    expect(deny).toHaveAttribute('aria-disabled', 'true')
    const allow = screen.getByRole('button', { name: /allow/i })
    expect(allow).toHaveAttribute('aria-disabled', 'true')
    await user.click(allow)
    await user.click(deny)
    expect(api.decide).toHaveBeenCalledTimes(1)
  })

  it('explains an invalid request instead of showing the consent form', async () => {
    api.describe.mockRejectedValue(
      createHttpError(new Response(null, { status: 422 }), {
        code: 'invalid_redirect_uri',
        message: 'redirect_uri is not registered for this client',
      }),
    )
    renderWithConsoleQuery(<McpAuthorizePage />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      enKnowledgeSpace['agents.authorizeInvalid'],
    )
    expect(screen.getByText('invalid_redirect_uri')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /allow/i })).not.toBeInTheDocument()
  })

  it('says the server is unavailable when it is turned off', async () => {
    api.describe.mockRejectedValue(
      createHttpError(new Response(null, { status: 404 }), {
        code: 'agent_access_unavailable',
        message: 'Agent access is not available',
      }),
    )
    renderWithConsoleQuery(<McpAuthorizePage />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      enKnowledgeSpace['agents.unavailable'],
    )
  })

  it('cannot approve while an admin has turned agent connections off', async () => {
    api.describe.mockResolvedValue(
      describedKnowledge({ agent_access_enabled: false, blocked_knowledge_base_ids: [] }),
    )
    renderWithConsoleQuery(<McpAuthorizePage />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      enKnowledgeSpace['agents.workspaceDisabled'],
    )
    expect(screen.getByRole('button', { name: /allow/i })).toBeDisabled()
  })

  it('names the refused bases inline and shows no toast when the decision fails', async () => {
    api.decide.mockRejectedValue(
      createHttpError(new Response(null, { status: 422 }), {
        code: 'knowledge_base_agent_access_blocked',
        message: 'blocked',
        details: { knowledge_base_ids: ['kb-handbook'] },
      }),
    )
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />, {
      queryClient: createConsoleQueryClient({ caches: createErrorToastCaches() }),
    })

    await user.click(await screen.findByRole('checkbox', { name: /Handbook/ }))
    await user.click(screen.getByRole('button', { name: /allow/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Personal agents are turned off for: Handbook',
    )
    expect(toast.error).not.toHaveBeenCalled()
  })

  it('shows the generic error for a refusal no section explains', async () => {
    api.describe.mockResolvedValue(describedOpenapi)
    api.decide.mockRejectedValue(
      createHttpError(new Response(null, { status: 422 }), {
        code: 'invalid_redirect_uri',
        message: 'nope',
      }),
    )
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpAuthorizePage />)

    await user.click(await screen.findByRole('button', { name: /allow/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      enKnowledgeSpace['agents.errorGeneric'],
    )
  })
})
