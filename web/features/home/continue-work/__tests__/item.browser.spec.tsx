import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { AppToaster } from '@/app/notifications/app-toaster'
import appMessages from '@/i18n/locales/en-US/app.json'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import explore from '@/i18n/locales/en-US/explore.json'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { guardUnexpectedFetch } from '@/test/unexpected-fetch'
import { AppACLPermission } from '@/utils/permission'
import { ContinueWork } from '../continue-work'
import { ContinueWorkItem } from '../item'

vi.unmock('react-i18next')
const preview = vi.hoisted(() => ({ enabled: false, canUpgrade: false, disableFirstApp: true }))
// boundary: The local configuration varies across the preview scenarios.
vi.mock(import('@/features/subscription-downgrade/preview-config'), () => ({
  subscriptionDowngradePreview: preview,
}))

const createApp = (overrides: Partial<RecentAppResponse> = {}): RecentAppResponse => ({
  id: 'app-1',
  name: 'Continue App',
  author_name: 'Alice',
  icon_type: 'emoji',
  icon: '🤖',
  icon_background: '#FFEAD5',
  icon_url: null,
  mode: 'chat',
  maintainer: 'maintainer-1',
  updated_at: Date.parse('2026-11-12T12:00:00Z') / 1000,
  permission_keys: [AppACLPermission.Edit],
  ...overrides,
})

async function renderRecents(content: ReactNode, rbacEnabled = true) {
  onTestFinished(guardUnexpectedFetch())
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app: appMessages, billing, common, explore } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: ['app.create_and_management'],
    currentWorkspace: { role: 'owner' },
    systemFeatures: { deployment_edition: 'CLOUD', rbac_enabled: rbacEnabled },
  })
  return render(
    <Providers>
      <NuqsTestingAdapter>
        <I18nextProvider i18n={i18n}>
          <button type="button">Before recent app</button>
          <div style={{ width: 400 }}>{content}</div>
          <AppToaster />
        </I18nextProvider>
      </NuqsTestingAdapter>
    </Providers>,
  )
}

const renderItem = (app: RecentAppResponse, rbacEnabled = true) =>
  renderRecents(<ContinueWorkItem app={app} />, rbacEnabled)

beforeEach(() => {
  preview.enabled = false
  preview.canUpgrade = false
  vi.setSystemTime(new Date('2026-11-12T12:05:00Z'))
})
afterEach(() => vi.useRealTimers())

it('names the keyboard entry separately from its author and real relative edit time', async () => {
  const screen = await renderItem(createApp())
  const link = screen.getByRole('link', { name: 'Continue App Chatbot', exact: true })
  await expect.element(link).toHaveAttribute('href', '/app/app-1/configuration')
  await expect.element(link).toHaveAccessibleDescription('Alice Edited 5 minutes ago')
  await expect.element(screen.getByText('Alice')).toBeVisible()
  await expect.element(screen.getByText('Edited 5 minutes ago')).toBeVisible()
  await screen.getByRole('button', { name: 'Before recent app' }).click()
  await userEvent.tab()
  await expect.element(link).toHaveFocus()
  expect(link.element().matches(':focus-visible')).toBe(true)
})

it.each([
  { permissions: [AppACLPermission.AccessConfig], rbac: true, path: 'access-config' },
  {
    permissions: [AppACLPermission.AccessConfig, AppACLPermission.AccessPointView],
    rbac: false,
    path: 'access-point',
  },
])('routes a restricted app to $path with RBAC $rbac', async ({ permissions, rbac, path }) => {
  const screen = await renderItem(createApp({ permission_keys: permissions }), rbac)
  await expect
    .element(screen.getByRole('link', { name: /Continue App/ }))
    .toHaveAttribute('href', `/app/app-1/${path}`)
})

it('explains preview-only access through the real notification for pointer, Enter and Space', async () => {
  const screen = await renderItem(createApp({ permission_keys: [AppACLPermission.Preview] }))
  const card = screen.getByRole('button', { name: 'Continue App Chatbot', exact: true })
  await expect.element(screen.getByRole('link', { name: /Continue App/ })).not.toBeInTheDocument()
  await expect.element(card).toHaveAccessibleDescription('Alice Edited 5 minutes ago')
  const warning = screen.getByRole('dialog', { name: appMessages.noAccessResourcePermission })
  for (const activate of [
    () => card.click(),
    () => userEvent.keyboard('{Enter}'),
    () => userEvent.keyboard(' '),
  ]) {
    await activate()
    await expect.element(warning).toBeVisible()
    await warning.hover()
    await warning.getByRole('button', { name: 'Close notification' }).click()
    await expect.element(warning).not.toBeInTheDocument()
    card.element().focus()
    await expect.element(card).toHaveFocus()
  }
})

it.each([true, false])(
  'locks only the first recent app with upgrade permission %s',
  async (canUpgrade) => {
    preview.enabled = true
    preview.canUpgrade = canUpgrade
    const screen = await renderRecents(
      <ContinueWork apps={[createApp(), createApp({ id: 'app-2', name: 'Other app' })]} />,
    )
    const card = screen.getByRole('button', { name: 'Continue App Chatbot', exact: true })
    await card.click()
    const dialog = screen.getByRole('dialog', { name: appMessages['studio.planLocked.title'] })
    await expect
      .element(dialog)
      .toHaveAccessibleDescription(
        canUpgrade
          ? appMessages['studio.planLocked.upgradeDescription']
          : appMessages['studio.planLocked.contactDescription'],
      )
    const upgrade = dialog.getByRole('button', { name: 'Upgrade', exact: true })
    if (canUpgrade) await expect.element(upgrade).toBeVisible()
    else await expect.element(upgrade).not.toBeInTheDocument()
    await dialog.getByRole('button', { name: 'Close' }).click()
    await expect.element(card).toHaveFocus()
    await expect
      .element(screen.getByRole('link', { name: 'Other app Chatbot', exact: true }))
      .toHaveAttribute('href', '/app/app-2/configuration')
  },
)
