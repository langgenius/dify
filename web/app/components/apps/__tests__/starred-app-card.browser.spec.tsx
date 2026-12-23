import type { AppListDialogHandles } from '../app-list-dialogs'
import { createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { createInstance } from 'i18next'
import { I18nextProvider } from 'react-i18next'
import { cdp, page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import appMessages from '@/i18n/locales/en-US/app.json'
import common from '@/i18n/locales/en-US/common.json'
import time from '@/i18n/locales/en-US/time.json'
import workflow from '@/i18n/locales/en-US/workflow.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { AppACLPermission } from '@/utils/permission'
import { AppCard } from '../app-card'
import { StarredAppList } from '../starred-app-list'

vi.unmock('react-i18next')

setupFakeApi({
  console: {
    tags: { get: () => [] },
    apps: { byAppId: { get: () => createAppDetailFixture() } },
  },
})

const longName = 'Quarterly Revenue Forecast Automation'
const author = 'Quarterly Revenue Analytics Team'

async function renderCard(
  variant: 'starred' | 'catalog' | 'preview',
  status: 'normal' | 'disabled' = 'normal',
) {
  await page.viewport(390, 844)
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
    name: variant === 'preview' ? 'Draft' : longName,
    maintainer: 'owner',
    permission_keys: [
      variant === 'preview' ? AppACLPermission.Preview : AppACLPermission.Edit,
      ...(status === 'disabled' ? [AppACLPermission.Delete] : []),
    ],
    mode: 'workflow',
    workflow: null,
  })
  const dialogs: AppListDialogHandles = {
    edit: createDialogHandle(),
    duplicate: createDialogHandle(),
    switchApp: createDialogHandle(),
    exportSecrets: createAlertDialogHandle(),
  }
  const item = {
    ...app,
    author_name: variant === 'preview' ? 'Alex' : author,
    is_starred: true,
    status,
  }
  const planLockDialog = createDialogHandle()
  return render(
    <NavigationProvider>
      <I18nextProvider i18n={i18n}>
        {variant === 'catalog' ? (
          <ul>
            <AppCard
              app={item}
              dialogs={dialogs}
              planLockDialog={planLockDialog}
              onDelete={vi.fn()}
            />
          </ul>
        ) : (
          <StarredAppList
            apps={[item]}
            dialogs={dialogs}
            planLockDialog={planLockDialog}
            onDelete={vi.fn()}
          />
        )}
      </I18nextProvider>
    </NavigationProvider>,
    { wrapper: ConsoleProvider },
  )
}

it.each(['starred', 'catalog'] as const)(
  'keeps touch actions clear of the badge and text on the %s card',
  async (variant) => {
    await cdp().send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
    onTestFinished(async () => {
      await cdp().send('Emulation.setTouchEmulationEnabled', { enabled: false })
    })
    const screen = await renderCard(variant)
    const link = screen.getByRole('link', { name: longName })
    await expect.element(link).toHaveAccessibleDescription('Unpublished')
    const badge = screen.getByText('Unpublished')
    await expect.element(badge).toBeVisible()
    const status = badge.element().getBoundingClientRect()
    const card = link.element().getBoundingClientRect()
    expect(Math.abs(status.top - card.top)).toBeLessThanOrEqual(1)
    expect(Math.abs(status.right - card.right)).toBeLessThanOrEqual(1)
    // The gradient starts above the buttons and must also clear the badge.
    const actions = screen.getByTestId('app-card-actions')
    await expect.element(actions).toBeVisible()
    expect(actions.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(status.bottom)
    const title = link.getByText(longName)
    const text =
      variant === 'starred' ? [title, link.getByText(author), link.getByText(/Edited at/)] : [title]
    for (const name of [`Star app: ${longName}`, `More actions for ${longName}`]) {
      const control = screen.getByRole('button', { name })
      await expect.element(control).toBeVisible()
      const bounds = control.element().getBoundingClientRect()
      expect(bounds.top).toBeGreaterThanOrEqual(status.bottom)
      expect(bounds.bottom).toBeLessThanOrEqual(card.bottom)
      for (const label of text) {
        expect(label.element().getBoundingClientRect().right).toBeLessThanOrEqual(bounds.left)
      }
    }
  },
)

it.each(['starred', 'catalog'] as const)(
  'overlays the badge without resizing the title when hovering the %s card',
  async (variant) => {
    const screen = await renderCard(variant)
    const link = screen.getByRole('link', { name: longName })
    await expect.element(link).toBeVisible()
    const title = link.getByText(longName).element()
    const width = title.getBoundingClientRect().width
    const badge = screen.getByText('Unpublished').element().getBoundingClientRect()
    await link.hover()
    const star = screen.getByRole('button', { name: `Star app: ${longName}` })
    await expect.element(star).toBeVisible()
    expect(star.element().getBoundingClientRect().top).toBeLessThan(badge.bottom)
    expect(title.getBoundingClientRect().width).toBe(width)
  },
)

it('makes the entire preview-only starred card clickable beneath the corner badge', async () => {
  const screen = await renderCard('preview')
  const button = screen.getByRole('button', { name: 'Draft' })
  await expect.element(button).toHaveAccessibleDescription('Unpublished')
  const badge = screen.getByText('Unpublished').element().getBoundingClientRect()
  expect(
    button.element().contains(document.elementFromPoint(badge.right - 4, badge.bottom - 4)),
  ).toBe(true)
})

it('keeps the lock visible next to the touch menu on an unpublished starred app', async () => {
  await cdp().send('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 1 })
  onTestFinished(async () => {
    await cdp().send('Emulation.setTouchEmulationEnabled', { enabled: false })
  })
  const screen = await renderCard('starred', 'disabled')
  const app = screen.getByRole('button', { name: longName, exact: true })
  await expect.element(app).toHaveAccessibleDescription('Unpublished')
  const menu = screen.getByRole('button', { name: `More actions for ${longName}` })
  await expect.element(menu).toBeVisible()
  const lock = page.elementLocator(
    screen.getByRole('listitem').element().querySelector('.i-ri-lock-line')!,
  )
  await expect.element(lock).toBeVisible()
  expect(lock.element().getBoundingClientRect().right).toBeLessThanOrEqual(
    menu.element().getBoundingClientRect().left,
  )
})

it('tabs from the catalog card link to its actions and then its tags', async () => {
  const screen = await renderCard('catalog')
  const link = screen.getByRole('link', { name: longName })
  await expect.element(link).toBeVisible()
  link.element().focus()
  for (const stop of [
    screen.getByRole('button', { name: `Star app: ${longName}` }),
    screen.getByRole('button', { name: `More actions for ${longName}` }),
    screen.getByRole('combobox', { name: new RegExp(`: ${longName}$`) }),
  ]) {
    await userEvent.keyboard('{Tab}')
    await expect.element(stop).toHaveFocus()
  }
})
