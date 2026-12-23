import { render } from 'vitest-browser-react'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { apiError, setupFakeApi } from '@/test/fake-api'
import { createTestNavigation } from '@/test/next-navigation'
import ActivateForm from '../activateForm'

const fake = setupFakeApi(() => ({
  console: { activate: { check: { get: () => ({ is_valid: false }) } } },
}))

const renderForm = (url: string) => {
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper()
  const { NavigationProvider } = createTestNavigation({ url })
  return render(
    <NavigationProvider>
      <ConsoleProvider>
        <ActivateForm />
      </ConsoleProvider>
    </NavigationProvider>,
  )
}

it('explains a failed check and repeats it on request', async () => {
  fake.console.activate.check.get.mockImplementationOnce(() => {
    throw apiError({ status: 500, message: 'Unavailable' })
  })
  const screen = await renderForm('/activate?token=invite-token')

  await expect.element(screen.getByRole('alert')).toBeVisible()
  await expect.element(screen.getByRole('progressbar')).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'common.operation.retry' }).click()
  await expect.element(screen.getByRole('heading', { name: 'login.invalid' })).toBeVisible()
})

it('treats a link without a token as invalid', async () => {
  const screen = await renderForm('/activate')

  await expect.element(screen.getByRole('heading', { name: 'login.invalid' })).toBeVisible()
  expect(fake.console.activate.check.get).not.toHaveBeenCalled()
})
