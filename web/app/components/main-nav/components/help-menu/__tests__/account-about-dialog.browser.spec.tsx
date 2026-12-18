import { render } from 'vitest-browser-react'
import { createTestNavigation } from '@/test/next-navigation'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import AccountAboutDialog from '../account-about-dialog'

it('reserves header height for the close button above the about dialog body', async () => {
  onTestFinished(guardUnexpectedFetch())
  const onOpenChange = vi.fn()
  const { NavigationProvider } = createTestNavigation({ url: '/apps' })

  const screen = await render(
    <NavigationProvider>
      <AccountAboutDialog
        open
        onOpenChange={onOpenChange}
        deploymentEdition="COMMUNITY"
        langGeniusVersionInfo={{
          current_env: 'PRODUCTION',
          current_version: '1.2.0',
          latest_version: '1.2.0',
          release_notes: 'https://github.com/langgenius/dify/releases',
          version: '1.2.0',
        }}
      />
    </NavigationProvider>,
  )

  const dialog = screen.getByRole('dialog', { name: 'common.userProfile.about' })
  await expect.element(dialog).toBeVisible()

  const closeButton = dialog.getByRole('button', { name: 'common.operation.close' })
  const logo = dialog.getByRole('img', { name: 'Dify' })
  await expect.element(closeButton).toBeVisible()
  await expect.element(logo).toBeVisible()

  const headerRect = closeButton.element().parentElement!.getBoundingClientRect()
  const closeRect = closeButton.element().getBoundingClientRect()
  const bodyRect = logo.element().parentElement!.getBoundingClientRect()
  const logoRect = logo.element().getBoundingClientRect()

  expect(closeRect.bottom).toBeLessThanOrEqual(headerRect.bottom)
  expect(headerRect.bottom).toBeLessThanOrEqual(bodyRect.top)
  expect(closeRect.bottom).toBeLessThanOrEqual(logoRect.top)

  // Click near the bottom of the close button to verify DialogBody does not overlap it.
  await closeButton.click({ position: { x: 16, y: 28 } })
  expect(onOpenChange).toHaveBeenCalledWith(false, expect.anything())
})
