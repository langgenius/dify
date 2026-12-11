import type { consoleClient } from '@/service/console'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import McpServerConnect from '../mcp-server-connect'

const api = vi.hoisted(() => ({
  mcpServer: vi.fn<typeof consoleClient.account.mcpServer.get>(),
  connections: vi.fn<typeof consoleClient.account.mcpServer.connections.get>(),
  workspaces: vi.fn<typeof consoleClient.workspaces.get>(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'account.mcpServer.get': api.mcpServer,
      'account.mcpServer.connections.get': api.connections,
      'workspaces.get': api.workspaces,
    }),
  }
})

const MCP_URL = 'https://api.dify.test/openapi/v1/mcp'
const OTHER_TAB = 'common.mcpConnect.otherClient'

const renderSection = () => renderWithConsoleQuery(<McpServerConnect />)

const renderAvailable = async () => {
  api.mcpServer.mockResolvedValue({ mcp_enabled: true, mcp_url: MCP_URL })
  renderSection()
  await screen.findByRole('heading', { name: 'accountSettings.mcpServer.title' })
}

beforeEach(() => {
  api.connections.mockResolvedValue({ data: [], limit: 50 })
  api.workspaces.mockResolvedValue({ workspaces: [] })
})

describe('McpServerConnect', () => {
  it('says the server is off instead of showing how to connect', async () => {
    api.mcpServer.mockResolvedValue({ mcp_enabled: false, mcp_url: MCP_URL })
    renderSection()

    expect(await screen.findByText('accountSettings.mcpServer.statusOff')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('accountSettings.mcpServer.offTitle')
    expect(screen.queryByText(MCP_URL)).not.toBeInTheDocument()
    expect(screen.queryByRole('tab')).not.toBeInTheDocument()
    // Signed-in agents stay listed so they can still be disconnected.
    expect(
      await screen.findByRole('heading', { name: 'accountSettings.mcpServer.agentsTitle' }),
    ).toBeInTheDocument()
  })

  it('shows nothing when the details cannot be loaded', async () => {
    api.mcpServer.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
    const { container } = renderSection()

    await waitFor(() => expect(api.mcpServer).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('shows the URL, transport and the Claude Code command first', async () => {
    await renderAvailable()

    expect(screen.getByText('accountSettings.mcpServer.statusOn')).toBeInTheDocument()
    expect(screen.getByText(MCP_URL)).toBeInTheDocument()
    expect(
      screen.getByText('common.mcpConnect.transport:{"name":"Streamable HTTP"}'),
    ).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Claude Code' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    expect(screen.getByRole('tabpanel')).toHaveTextContent(
      `claude mcp add --transport http dify ${MCP_URL}`,
    )
  })

  it('shows one agent at a time', async () => {
    const user = userEvent.setup()
    await renderAvailable()

    await user.click(screen.getByRole('tab', { name: 'Codex' }))

    const panel = screen.getByRole('tabpanel')
    expect(panel).toHaveTextContent(`codex mcp add dify --url ${MCP_URL}`)
    expect(panel).toHaveTextContent('codex mcp login dify')
    expect(panel).not.toHaveTextContent('claude mcp add')
  })

  it('lists what a generic client form asks for under Other', async () => {
    const user = userEvent.setup()
    await renderAvailable()

    await user.click(screen.getByRole('tab', { name: OTHER_TAB }))

    const panel = screen.getByRole('tabpanel')
    const valueOf = (label: string) =>
      within(panel).getByText(label).parentElement?.querySelector('dd')
    expect(valueOf('common.mcpConnect.serverName')).toHaveTextContent('dify')
    expect(valueOf('common.mcpConnect.connectionType')).toHaveTextContent('HTTPStreamable HTTP')
    expect(valueOf('common.mcpConnect.url')).toHaveTextContent(MCP_URL)
    expect(valueOf('common.mcpConnect.authentication')).toHaveTextContent('OAuth')
  })

  it('keeps the personal token config folded and matches it to the chosen tab', async () => {
    const user = userEvent.setup()
    await renderAvailable()

    const summary = screen.getByText('common.mcpConnect.tokenTitle')
    const details = summary.closest('details')
    expect(details).not.toHaveAttribute('open')

    await user.click(summary)

    expect(details).toHaveAttribute('open')
    expect(details).toHaveTextContent('accountSettings.mcpServer.tokenHint')
    expect(details).toHaveTextContent(`"Authorization": "Bearer $${'{DIFY_TOKEN}'}"`)
    expect(details).not.toHaveTextContent('bearer_token_env_var')

    await user.click(screen.getByRole('tab', { name: 'Codex' }))
    expect(details).toHaveTextContent('bearer_token_env_var = "DIFY_TOKEN"')

    await user.click(screen.getByRole('tab', { name: OTHER_TAB }))
    expect(details).toHaveTextContent('common.mcpConnect.otherClientToken')
    expect(details).not.toHaveTextContent('bearer_token_env_var')
  })
})
