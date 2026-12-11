import type { consoleClient } from '@/service/console'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import McpServerConnect from '../mcp-server-connect'

const api = vi.hoisted(() => ({
  mcpServer: vi.fn<typeof consoleClient.account.mcpServer.get>(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'account.mcpServer.get': api.mcpServer,
    }),
  }
})

const MCP_URL = 'https://api.dify.test/openapi/v1/mcp'

const renderSection = () => renderWithConsoleQuery(<McpServerConnect />)

describe('McpServerConnect', () => {
  it('shows nothing while the deployment does not offer the server', async () => {
    api.mcpServer.mockResolvedValue({ available: false, mcp_url: MCP_URL })
    const { container } = renderSection()

    await waitFor(() => expect(api.mcpServer).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('shows nothing when the details cannot be loaded', async () => {
    api.mcpServer.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))
    const { container } = renderSection()

    await waitFor(() => expect(api.mcpServer).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it('gives the URL, transport and the commands that add the server as dify', async () => {
    api.mcpServer.mockResolvedValue({ available: true, mcp_url: MCP_URL })
    renderSection()

    expect(
      await screen.findByRole('heading', { name: 'accountSettings.mcpServer.title' }),
    ).toBeInTheDocument()
    expect(screen.getByText(MCP_URL)).toBeInTheDocument()
    expect(
      screen.getByText('common.mcpConnect.transport:{"name":"Streamable HTTP"}'),
    ).toBeInTheDocument()
    expect(screen.getByText(`claude mcp add --transport http dify ${MCP_URL}`)).toBeInTheDocument()
    expect(screen.getByText(`codex mcp add dify --url ${MCP_URL}`)).toBeInTheDocument()
    expect(screen.getByText('codex mcp login dify')).toBeInTheDocument()
  })

  it('keeps the personal token config folded until asked for', async () => {
    const user = userEvent.setup()
    api.mcpServer.mockResolvedValue({ available: true, mcp_url: MCP_URL })
    renderSection()

    const summary = await screen.findByText('accountSettings.mcpServer.tokenTitle')
    const details = summary.closest('details')
    expect(details).not.toHaveAttribute('open')

    await user.click(summary)

    expect(details).toHaveAttribute('open')
    expect(details).toHaveTextContent('bearer_token_env_var = "DIFY_TOKEN"')
    expect(details).toHaveTextContent(`"Authorization": "Bearer $${'{DIFY_TOKEN}'}"`)
  })
})
