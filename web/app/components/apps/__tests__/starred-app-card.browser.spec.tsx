import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { cdp, page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import appMessages from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import time from '@/i18n/locales/en-US/time.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { AppACLPermission } from '@/utils/permission'
import { StarredAppList } from '../starred-app-list'

vi.unmock('react-i18next')

it('keeps the status clear of touch controls when a starred workflow has a long name', async () => {
  await page.viewport(390, 844)
  await cdp().send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  onTestFinished(async () => {
    await cdp().send('Emulation.setTouchEmulationEnabled', { enabled: false })
  })
  const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    accountProfile: { id: 'owner' },
  })
  const { NavigationProvider } = createTestNavigation({ url: '/apps' })
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app: appMessages, common, time, workflow } },
    keySeparator: false,
  })
  const app = createAppDetailFixture({
    name: 'Quarterly Revenue Forecast Automation',
    maintainer: 'owner',
    permission_keys: [AppACLPermission.Edit],
    mode: 'workflow',
    workflow: null,
  })
  const screen = await render(
    <NavigationProvider>
      <I18nextProvider i18n={i18n}>
        <StarredAppList
          apps={[{ ...app, is_starred: true }]}
          dialogs={{
            edit: createDialogHandle(),
            duplicate: createDialogHandle(),
            switchApp: createDialogHandle(),
            exportSecrets: createAlertDialogHandle(),
          }}
          onDelete={vi.fn()}
        />
      </I18nextProvider>
    </NavigationProvider>,
    { wrapper: ConsoleProvider },
  )

  const link = screen.getByRole('link', { name: app.name })
  await expect.element(link).toHaveAccessibleDescription('Unpublished')
  const badge = screen.getByText('Unpublished')
  await expect.element(badge).toBeVisible()
  const status = badge.element().getBoundingClientRect()
  const card = link.element().getBoundingClientRect()
  expect(Math.abs(status.top - card.top)).toBeLessThanOrEqual(1)
  expect(Math.abs(status.right - card.right)).toBeLessThanOrEqual(1)
  for (const name of [`Star app: ${app.name}`, `More actions for ${app.name}`]) {
    const control = screen.getByRole('button', { name })
    await expect.element(control).toBeVisible()
    expect(control.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(status.bottom)
  }
})
