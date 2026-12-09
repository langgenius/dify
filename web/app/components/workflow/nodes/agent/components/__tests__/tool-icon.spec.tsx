import type { ToolProviderApiEntityResponse as ToolProvider } from '@dify/contracts/api/console/workspaces/types.gen'
import { fireEvent, screen } from '@testing-library/react'
import { MARKETPLACE_API_PREFIX } from '@/features/marketplace/api'
import { renderWithConsoleQuery as render } from '@/test/console/query-data'
import { createToolProviderFixture } from '@/test/console/tool-provider-fixture'
import { ToolIcon } from '../tool-icon'

let mockBuiltInTools: ToolProvider[] | undefined
let mockCustomTools: ToolProvider[] | undefined
let mockWorkflowTools: ToolProvider[] | undefined
let mockMcpTools: ToolProvider[] | undefined

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'workspaces.current.tools.builtin.get': async () => mockBuiltInTools ?? new Promise(() => {}),
      'workspaces.current.tools.api.get': async () => mockCustomTools ?? new Promise(() => {}),
      'workspaces.current.tools.workflow.get': async () =>
        mockWorkflowTools ?? new Promise(() => {}),
      'workspaces.current.tools.mcp.get': async () => mockMcpTools ?? new Promise(() => {}),
    }),
  }
})

describe('agent/tool-icon', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockBuiltInTools = []
    mockCustomTools = []
    mockWorkflowTools = []
    mockMcpTools = []
  })

  it('should render a string icon, recover from fetch errors, and keep installed tools warning-free', async () => {
    mockBuiltInTools = [
      createToolProviderFixture({
        name: 'author/tool-a',
        icon: 'https://example.com/tool-a.png',
        is_team_authorization: true,
      }),
    ]

    render(<ToolIcon id="tool-1" providerName="author/tool-a" />)

    const identity = await screen.findByRole('img', { name: 'tool-a' })
    const icon = identity.querySelector('img')!
    expect(icon).toHaveAttribute('src', 'https://example.com/tool-a.png')

    expect(screen.queryByText(/toolNot(?:Install|Authorized)Tooltip/)).not.toBeInTheDocument()

    fireEvent.error(icon)
    expect(identity.querySelector('img')).not.toBeInTheDocument()
    expect(identity).toHaveAccessibleName('tool-a')
  })

  it('should render authorization and installation warnings with the correct icon sources', async () => {
    mockWorkflowTools = [
      createToolProviderFixture({
        id: 'author/tool-b',
        icon: {
          content: 'B',
          background: '#fff',
        },
        is_team_authorization: false,
      }),
    ]

    const { rerender } = render(<ToolIcon id="tool-2" providerName="author/tool-b" />)

    expect(
      await screen.findByText('workflow.nodes.agent.toolNotAuthorizedTooltip:{"tool":"tool-b"}'),
    ).toBeInTheDocument()

    mockWorkflowTools = []
    rerender(<ToolIcon id="tool-3" providerName="market/tool-c" />)

    const marketplaceIcon = await screen.findByRole('img', { name: 'tool-c' })
    expect(marketplaceIcon.querySelector('img')).toHaveAttribute(
      'src',
      `${MARKETPLACE_API_PREFIX}/plugins/market/tool-c/icon`,
    )
    expect(
      screen.getByText('workflow.nodes.agent.toolNotInstallTooltip:{"tool":"tool-c"}'),
    ).toBeInTheDocument()
  })

  it('resolves an uninstalled legacy provider name to its marketplace package', async () => {
    render(<ToolIcon id="tool-5" providerName="jina" providerType="builtin" />)

    const identity = await screen.findByRole('img', { name: 'jina' })
    expect(identity.querySelector('img')).toHaveAttribute(
      'src',
      `${MARKETPLACE_API_PREFIX}/plugins/langgenius/jina_tool/icon`,
    )
  })

  it('shows the known light icon while an unrelated collection is still loading', async () => {
    mockMcpTools = undefined
    mockBuiltInTools = [
      createToolProviderFixture({
        id: 'acme/report',
        name: 'report',
        icon: '/day.svg',
        icon_dark: '/night.svg',
      }),
    ]
    render(
      <ToolIcon
        id="report"
        providerType="builtin"
        providerId="acme/report"
        providerName="report"
      />,
    )
    const identity = await screen.findByRole('img', { name: 'report' })
    expect(identity.querySelector('img')).toHaveAttribute('src', '/day.svg')
  })

  it('keeps a removed private provider with a public name off the marketplace', async () => {
    mockBuiltInTools = [
      createToolProviderFixture({
        id: 'langgenius/jina_tool/jina',
        name: 'jina',
        icon: '/official.svg',
      }),
    ]
    render(
      <ToolIcon id="private" providerType="mcp" providerId="private-server" providerName="jina" />,
    )
    const identity = await screen.findByRole('img', { name: 'jina' })
    expect(identity.querySelector('img')).toBeNull()
    expect(screen.getByText(/toolNotInstallTooltip/)).toBeInTheDocument()
  })

  it('does not show a broken image or authorization warning while tool data is loading', () => {
    mockBuiltInTools = undefined

    render(<ToolIcon id="tool-4" providerName="author/tool-d" />)
    expect(screen.queryByText(/toolNot(?:Install|Authorized)Tooltip/)).not.toBeInTheDocument()

    expect(screen.queryByRole('img', { name: 'tool-d' })).not.toBeInTheDocument()
  })
})
