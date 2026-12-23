import type { AccountMcpConnectionResponse } from '@dify/contracts/api/console/account/types.gen'
import type { consoleClient } from '@/service/console'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import McpConnections from '../mcp-connections'

const api = vi.hoisted(() => ({
  connections: vi.fn<typeof consoleClient.account.mcpServer.connections.get>(),
  disconnect: vi.fn<typeof consoleClient.account.mcpServer.connections.byGrantId.delete>(),
  workspaces: vi.fn<typeof consoleClient.workspaces.get>(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'account.mcpServer.connections.get': api.connections,
      'account.mcpServer.connections.byGrantId.delete': api.disconnect,
      'workspaces.get': api.workspaces,
    }),
  }
})

const connection = (
  overrides: Partial<AccountMcpConnectionResponse>,
): AccountMcpConnectionResponse => ({
  id: 'grant-1',
  name: 'Claude Code',
  workspace_id: 'tenant-1',
  scopes: ['openapi:read'],
  created_at: '2026-12-01T00:00:00Z',
  expires_at: '2027-01-10T00:00:00Z',
  last_used_at: null,
  ...overrides,
})

const CLAUDE = connection({ scopes: ['openapi:read', 'openapi:write'] })
const CURSOR = connection({ id: 'grant-2', name: 'Cursor', workspace_id: null })
const CODEX = connection({ id: 'grant-3', name: 'Codex', workspace_id: 'tenant-gone' })

const rowOf = (name: string) => {
  const row = screen.getByText(name).closest('tr')
  if (!row) throw new Error(`no row for ${name}`)
  return row
}

beforeEach(() => {
  vi.clearAllMocks()
  api.workspaces.mockResolvedValue({
    workspaces: [{ id: 'tenant-1', name: 'Acme', current: true, member_status: 'active' }],
  })
})

describe('McpConnections', () => {
  it('lists each agent with its access, workspace and the count against the limit', async () => {
    api.connections.mockResolvedValue({ data: [CLAUDE, CURSOR, CODEX], limit: 50 })
    renderWithConsoleQuery(<McpConnections />)

    await screen.findByText('Claude Code')
    expect(
      screen.getByText('accountSettings.mcpServer.agentsCount:{"used":3,"limit":50}'),
    ).toBeInTheDocument()
    expect(rowOf('Claude Code')).toHaveTextContent('knowledgeSpace.agents.scopeOpenapiWrite')
    expect(await within(rowOf('Claude Code')).findByText('Acme')).toBeInTheDocument()
    expect(rowOf('Cursor')).toHaveTextContent('knowledgeSpace.agents.scopeOpenapiRead')
    expect(rowOf('Cursor')).toHaveTextContent('accountSettings.personalAccessToken.allWorkspaces')
    // A workspace the member can no longer see is shown by its id, not given a made-up name.
    expect(rowOf('Codex')).toHaveTextContent('tenant-gone')
    expect(screen.queryByText('accountSettings.mcpServer.agentsFull:{"limit":50}')).toBeNull()
  })

  it('says when no agent is signed in', async () => {
    api.connections.mockResolvedValue({ data: [], limit: 50 })
    renderWithConsoleQuery(<McpConnections />)

    expect(await screen.findByText('accountSettings.mcpServer.noAgents')).toBeInTheDocument()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('warns once the member is at the limit', async () => {
    api.connections.mockResolvedValue({ data: [CLAUDE, CURSOR], limit: 2 })
    renderWithConsoleQuery(<McpConnections />)

    expect(await screen.findByRole('status')).toHaveTextContent(
      'accountSettings.mcpServer.agentsFull:{"limit":2}',
    )
  })

  it('disconnects an agent after confirming and refreshes the list', async () => {
    api.connections
      .mockResolvedValueOnce({ data: [CLAUDE, CURSOR], limit: 50 })
      .mockResolvedValue({ data: [CURSOR], limit: 50 })
    api.disconnect.mockResolvedValue(undefined)
    const user = userEvent.setup()
    renderWithConsoleQuery(<McpConnections />)

    await user.click(
      await screen.findByRole('button', {
        name: 'accountSettings.mcpServer.disconnectLabel:{"name":"Claude Code"}',
      }),
    )
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent(
      'accountSettings.mcpServer.disconnectTitle:{"name":"Claude Code"}',
    )
    await user.click(
      within(dialog).getByRole('button', { name: 'accountSettings.mcpServer.disconnect' }),
    )

    await waitFor(() => expect(screen.queryByText('Claude Code')).not.toBeInTheDocument())
    expect(api.disconnect.mock.calls[0]?.[0]).toEqual({ params: { grant_id: 'grant-1' } })
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  })

  it('offers a retry when the list cannot be loaded', async () => {
    api.connections.mockRejectedValue(createHttpError(new Response(null, { status: 500 })))
    renderWithConsoleQuery(<McpConnections />)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'accountSettings.mcpServer.agentsLoadError',
    )
    expect(screen.getByRole('button', { name: 'common.operation.retry' })).toBeInTheDocument()
  })
})
