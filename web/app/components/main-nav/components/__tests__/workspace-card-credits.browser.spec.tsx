import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { hold, installFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import { WorkspaceCard } from '../workspace-card'

it.each([
  { remaining: 1_000, formatted: '1,000', label: 'modelProvider.quotaLowBalance' },
  { remaining: 0, formatted: '0', label: 'modelProvider.card.quotaExhausted' },
])(
  'describes a sidebar balance of $remaining credits after the credit pool loads',
  async ({ remaining, formatted, label }) => {
    const totalCredits = 10_000
    const fake = installFakeApi({
      console: {
        workspaces: {
          current: {
            modelProviders: {
              credits: {
                get: () => ({
                  pool_type: 'paid',
                  quota_limit: totalCredits,
                  quota_used: totalCredits - remaining,
                  remaining_credits: remaining,
                  is_unlimited: false,
                  is_exhausted: remaining === 0,
                  exhausted_at: null,
                  next_credit_reset_date: null,
                }),
              },
            },
          },
        },
      },
    })
    onTestFinished(fake)
    const credits = hold(fake.console.workspaces.current.modelProviders.credits.get)
    const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
      currentWorkspace: { name: 'Solar Studio', plan: 'team', credits: 1_250 },
      systemFeatures: { deployment_edition: 'CLOUD' },
    })
    const { NavigationProvider } = createTestNavigation({ url: '/apps' })
    const screen = await render(
      <ConsoleProvider>
        <NuqsTestingAdapter>
          <WorkspaceCard />
        </NuqsTestingAdapter>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )

    await credits.arrived
    await expect
      .element(screen.getByRole('link', { name: '1,250 navigation.mainNav.workspace.creditsUnit' }))
      .toBeVisible()

    credits.release()

    const link = screen.getByRole('link', {
      name: `${formatted} navigation.mainNav.workspace.creditsUnit`,
    })
    await expect.element(link).toHaveAccessibleDescription(`modelProvider.${label}`)
    await expect.element(link).toHaveAttribute('href', '/integrations/model-provider')
  },
)
