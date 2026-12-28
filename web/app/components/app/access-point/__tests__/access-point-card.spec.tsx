import type { AccessPointStatus } from '@/app/components/base/access-point/status'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AccessPointCard } from '@/app/components/base/access-point/card'
import { render } from '@/test/console/render'

function renderStatusCard(status: AccessPointStatus, statusLabel: string) {
  render(
    <AccessPointCard
      title="Web App"
      description="Web application access"
      icon="i-ri-robot-2-line"
      status={status}
      statusLabel={statusLabel}
      onEnabledChange={vi.fn()}
    >
      Access URL
    </AccessPointCard>,
  )
}

describe('AccessPointCard', () => {
  it('renders the loading state as busy without a switch', () => {
    renderStatusCard('loading', 'common.loading')

    expect(screen.getByText('common.loading')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Web App' })).toHaveAttribute('aria-busy', 'true')
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it.each<[AccessPointStatus, string]>([
    ['unsupported', 'deployments.studio.accessPoint.notSupported'],
    ['unavailable', 'deployments.health.ENVIRONMENT_STATUS_FAILED'],
  ])('renders the %s state independently without busy status', (status, label) => {
    renderStatusCard(status, label)

    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Web App' })).not.toHaveAttribute('aria-busy')
    expect(screen.queryByRole('switch')).not.toBeInTheDocument()
  })

  it('keeps an unavailable switch focusable and explains why it is disabled', async () => {
    const user = userEvent.setup()
    const onEnabledChange = vi.fn()
    render(
      <AccessPointCard
        title="Web App"
        description="Web application access"
        icon="i-ri-robot-2-line"
        status="disabled"
        statusLabel="Disabled"
        switchDisabled
        switchDisabledReason="Publish first"
        switchLabel="Toggle Web App"
        onEnabledChange={onEnabledChange}
      >
        Access URL
      </AccessPointCard>,
    )

    const accessSwitch = screen.getByRole('switch', { name: 'Toggle Web App' })
    expect(accessSwitch).toHaveAttribute('aria-disabled', 'true')

    await user.tab()
    expect(accessSwitch).toHaveFocus()
    expect(await screen.findByText('Publish first')).toBeVisible()

    await user.click(accessSwitch)
    expect(onEnabledChange).not.toHaveBeenCalled()
  })
})
