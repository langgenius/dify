import type { Dependency } from '@/app/components/plugins/types'
import { render, screen } from '@testing-library/react'
import { useStore as usePluginDependencyStore } from '@/app/components/workflow/plugin-dependency/store'

const mocks = vi.hoisted(() => ({
  isAgentV2Enabled: vi.fn(),
}))

vi.mock('@/app/components/plugins/install-plugin/install-bundle', () => ({
  default: ({ open = true, fromDSLPayload }: { open?: boolean; fromDSLPayload: Dependency[] }) =>
    !open ? null : (
      <div role="dialog" aria-label="Install missing plugins">
        {`bundle-size:${fromDSLPayload.length}`}
      </div>
    ),
}))

// boundary: the flag is supplied by the deployment environment.
vi.mock('@/features/agent-v2/feature-flag', () => ({
  isAgentV2Enabled: () => mocks.isAgentV2Enabled(),
}))

describe('RosterLayout', () => {
  beforeEach(() => {
    mocks.isAgentV2Enabled.mockReturnValue(true)
    usePluginDependencyStore.setState({ dependencies: [] })
  })

  it('should show the missing-plugin installer across Agent routes', async () => {
    usePluginDependencyStore.setState({
      dependencies: [
        {
          type: 'marketplace',
          value: {
            organization: 'langgenius',
            plugin: 'sample-plugin',
            version: '1.0.0',
            plugin_unique_identifier: 'langgenius/sample-plugin:1.0.0',
          },
        },
      ],
    })
    const { default: RosterLayout } = await import('../layout')

    render(
      <RosterLayout>
        <div>Agent route content</div>
      </RosterLayout>,
    )

    expect(screen.getByRole('dialog', { name: 'Install missing plugins' })).toHaveTextContent(
      'bundle-size:1',
    )
    expect(screen.getByText('Agent route content')).toBeInTheDocument()
  })

  it('shows the not-found page instead of Agent routes when Agent v2 is disabled', async () => {
    mocks.isAgentV2Enabled.mockReturnValue(false)
    const { default: RosterLayout } = await import('../layout')

    render(
      <RosterLayout>
        <div>Roster content</div>
      </RosterLayout>,
    )

    expect(screen.getByRole('heading', { name: '404' })).toBeInTheDocument()
    expect(screen.queryByText('Roster content')).not.toBeInTheDocument()
  })
})
