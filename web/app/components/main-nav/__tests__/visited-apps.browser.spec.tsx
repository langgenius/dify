import type { ThemePreference } from '@/features/theme/theme'
import { ThemeProvider } from '@/features/theme/provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { allowNextThemesScriptWarning } from '@/test/next-themes'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { MainNavFooter } from '../index'

// boundary: the Console base path is supplied by the deployment.
vi.mock('@/utils/var', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/var')>()),
  basePath: '/dify',
}))

function renderFooter(
  webappUrl: string,
  accountLoginEnabled: boolean,
  preference: ThemePreference = 'system',
) {
  allowNextThemesScriptWarning()
  onTestFinished(guardUnexpectedFetch())
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { name: 'Current User', email: 'current@example.com' },
    features: {
      education: { enabled: false },
      end_user_auth_enabled: !accountLoginEnabled,
      webapp_account_login_enabled: accountLoginEnabled,
    },
    systemFeatures: { webapp_url: webappUrl },
  })
  const { wrapper: NuqsProvider } = createNuqsTestWrapper()
  return render(
    <ConsoleProvider>
      <NuqsProvider>
        <ThemeProvider defaultPreference={preference}>
          <MainNavFooter />
        </ThemeProvider>
      </NuqsProvider>
    </ConsoleProvider>,
  )
}

// spec: webapp-auth-and-passport/my-apps-follows-the-console-appearance-from-visited-apps
it.each([
  [
    'https://webapp.example.com/web-prefix',
    'https://webapp.example.com/web-prefix/my-apps',
    'light',
  ],
  ['/web-prefix', '/web-prefix/my-apps', 'dark'],
  ['', '/my-apps', 'system'],
] as const)(
  'opens Visited apps outside the account menu using the runtime prefix %s',
  async (webappUrl, expectedHref, preference) => {
    const screen = await renderFooter(webappUrl, true, preference)

    const visitedApps = screen.getByRole('link', { name: 'navigation.mainNav.visitedApps' })
    await expect.element(visitedApps).toBeVisible()
    await expect
      .element(visitedApps)
      .toHaveAttribute('href', `${expectedHref}?console_theme=${preference}`)
    await expect.element(visitedApps).toHaveAttribute('target', '_blank')
    await expect.element(visitedApps).toHaveAttribute('rel', 'noopener noreferrer')

    await screen.getByRole('button', { name: /accountSettings.account.account/ }).click()
    await expect.element(screen.getByRole('menu')).toBeVisible()
    await expect
      .element(screen.getByRole('menuitem', { name: 'app.endUser.myApps' }))
      .not.toBeInTheDocument()
    await expect.element(visitedApps).toBeVisible()
  },
)

it('omits the Visited apps section when Web App Account sign-in is disabled', async () => {
  const screen = await renderFooter('/web-prefix', false)

  await expect
    .element(screen.getByRole('button', { name: /accountSettings.account.account/ }))
    .toBeVisible()
  await expect
    .element(screen.getByRole('navigation', { name: 'navigation.mainNav.visitedApps' }))
    .not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('link', { name: 'navigation.mainNav.visitedApps' }))
    .not.toBeInTheDocument()
})
