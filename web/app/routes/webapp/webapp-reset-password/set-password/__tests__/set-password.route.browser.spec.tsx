import axe from 'axe-core'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi, route } from '@/test/fake-api'
import { createTestNavigation } from '@/test/navigation'
import { Component as ChangePasswordForm } from '../set-password.route'

it('inherits the dark shell surface instead of forcing a white form background in dark mode', async () => {
  onTestFinished(() => {
    document.documentElement.dataset.theme = 'light'
  })
  document.documentElement.dataset.theme = 'dark'

  const { wrapper: QueryProvider, queryClient } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const { NavigationProvider } = createTestNavigation({
    url: '/webapp-reset-password/set-password?token=reset-token',
  })

  const screen = await render(
    <QueryProvider>
      <NavigationProvider>
        <div className="bg-background-default-subtle p-6">
          <ChangePasswordForm />
        </div>
      </NavigationProvider>
    </QueryProvider>,
  )

  const submitButton = screen.getByRole('button', { name: 'login.changePasswordBtn' })
  await expect.element(submitButton).toBeVisible()
  const formEl = submitButton.element().closest('form')!
  expect(formEl).not.toBeNull()
  expect(getComputedStyle(formEl).backgroundColor).toBe('rgba(0, 0, 0, 0)')

  const contrastResults = await axe.run(screen.container, {
    runOnly: { type: 'rule', values: ['color-contrast'] },
  })
  expect(contrastResults.violations).toEqual([])
})

it('returns to the full web app URL after the password is changed', async () => {
  const returnUrl = '/chat/app-code?name=Alice&city=Tokyo#section'
  onTestFinished(
    installFakeApi({
      routes: [route('POST', 'public', '/forgot-password/resets', () => ({ result: 'success' }))],
    }),
  )
  const { wrapper: QueryProvider, queryClient } = createConsoleQueryWrapper()
  onTestFinished(() => queryClient.clear())
  const params = new URLSearchParams({ token: 'reset-token', redirect_url: returnUrl })
  const { NavigationProvider } = createTestNavigation({
    url: `/webapp-reset-password/set-password?${params.toString()}`,
  })

  const screen = await render(
    <QueryProvider>
      <NavigationProvider>
        <ChangePasswordForm />
      </NavigationProvider>
    </QueryProvider>,
  )

  await screen.getByLabelText('accountSettings.account.newPassword').fill('ValidPass123!')
  await screen.getByLabelText('accountSettings.account.confirmPassword').fill('ValidPass123!')
  await screen.getByRole('button', { name: 'login.changePasswordBtn' }).click()

  const signInLink = screen.getByRole('link', { name: /login\.passwordChanged/ })
  await expect.element(signInLink).toBeVisible()
  const signInUrl = new URL(signInLink.element().getAttribute('href')!, window.location.origin)
  expect(signInUrl.pathname).toBe('/webapp-signin')
  expect(signInUrl.searchParams.get('redirect_url')).toBe(returnUrl)
})
