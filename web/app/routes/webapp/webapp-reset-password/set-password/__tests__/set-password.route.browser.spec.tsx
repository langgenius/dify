import axe from 'axe-core'
import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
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
