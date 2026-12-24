import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { render } from '@/test/render-with-router'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { MainNavFooter } from '../index'

// boundary: the Console base path is supplied by the deployment.
vi.mock('@/utils/var', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/utils/var')>()),
  basePath: '/dify',
}))
vi.mock('next-themes', () => ({
  useTheme: () => ({ theme: 'system', setTheme: vi.fn() }),
}))

function renderFooter(webappUrl: string, accountLoginEnabled: boolean) {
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
        <MainNavFooter />
      </NuqsProvider>
    </ConsoleProvider>,
  )
}

it.each([
  ['https://webapp.example.com/web-prefix', 'https://webapp.example.com/web-prefix/my-apps'],
  ['/web-prefix', '/web-prefix/my-apps'],
  ['', '/my-apps'],
])(
  'opens Visited apps outside the account menu using the runtime prefix %s',
  async (webappUrl, expectedHref) => {
    const screen = await renderFooter(webappUrl, true)

    const visitedApps = screen.getByRole('link', { name: 'navigation.mainNav.visitedApps' })
    await expect.element(visitedApps).toBeVisible()
    await expect.element(visitedApps).toHaveAttribute('href', expectedHref)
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
