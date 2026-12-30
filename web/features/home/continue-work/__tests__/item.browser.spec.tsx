import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { AppRetentionAdjustmentResponse } from '@dify/contracts/api/console/billing/types.gen'
import type { ReactNode } from 'react'
import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { userEvent } from 'vite-plus/test/browser'
import { AppToaster } from '@/app/notifications/app-toaster'
import appMessages from '@/i18n/locales/en-US/app.json'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import explore from '@/i18n/locales/en-US/explore.json'
import { consoleQuery } from '@/service/console'
import { TEST_APP_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { installFakeApi } from '@/test/fake-api'
import { createAppDetailFixture, unavailableAppRetentionAdjustment } from '@/test/fixtures/app'
import { render } from '@/test/render-with-router'
import { AppACLPermission } from '@/utils/permission'
import { ContinueWork } from '../continue-work'
import { ContinueWorkItem } from '../item'

vi.unmock('react-i18next')

const createApp = (overrides: Partial<RecentAppResponse> = {}): RecentAppResponse => ({
  id: 'app-1',
  name: 'Continue App',
  author_name: 'Alice',
  icon_type: 'emoji',
  icon: '🤖',
  icon_background: '#FFEAD5',
  icon_url: null,
  mode: 'chat',
  status: 'normal',
  maintainer: 'maintainer-1',
  updated_at: Date.parse('2026-11-12T12:00:00Z') / 1000,
  permission_keys: [AppACLPermission.Edit],
  ...overrides,
})

async function renderRecents(
  content: ReactNode,
  apps: RecentAppResponse[],
  rbacEnabled = true,
  role: 'owner' | 'editor' | 'admin' = 'owner',
  edition: 'CLOUD' | 'ENTERPRISE' = 'ENTERPRISE',
  adjustment: AppRetentionAdjustmentResponse = unavailableAppRetentionAdjustment,
) {
  const fake = installFakeApi({
    console: {
      billing: {
        appRetentionAdjustment: {
          get: () => adjustment,
        },
      },
    },
  })
  onTestFinished(fake)
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app: appMessages, billing, common, explore } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: ['app.create_and_management'],
    currentWorkspace: { role, plan: edition === 'CLOUD' ? 'sandbox' : null },
    systemFeatures: { deployment_edition: edition, rbac_enabled: rbacEnabled },
  })
  for (const app of apps) {
    queryClient.setQueryData(
      consoleQuery.apps.byAppId.get.queryKey({ input: { params: { app_id: app.id } } }),
      createAppDetailFixture({ id: app.id, name: app.name }),
    )
  }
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
  renderRecents(<ContinueWorkItem app={app} />, [app], rbacEnabled)

beforeEach(() => {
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
  'locks the disabled recent app with upgrade permission %s',
  async (canUpgrade) => {
    const apps = [createApp(), createApp({ id: 'app-2', name: 'Disabled app', status: 'disabled' })]
    const screen = await renderRecents(
      <ContinueWork apps={apps} />,
      apps,
      true,
      canUpgrade ? 'owner' : 'editor',
      'CLOUD',
    )
    const card = screen.getByRole('button', { name: 'Disabled app Chatbot', exact: true })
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
    await expect.poll(() => upgrade.elements().length).toBe(Number(canUpgrade))
    await expect
      .element(dialog.getByRole('button', { name: 'Choose apps to keep' }))
      .not.toBeInTheDocument()
    await dialog.getByRole('button', { name: 'Close' }).click()
    await expect.element(card).toHaveFocus()
    await expect
      .element(screen.getByRole('link', { name: 'Continue App Chatbot', exact: true }))
      .toHaveAttribute('href', '/app/app-1/configuration')
  },
)

// spec: app-availability/review-retention-from-a-disabled-recent-app
it.each(['owner', 'admin'] as const)(
  'opens a disabled recent app as %s during an open adjustment',
  async (role) => {
    const apps = [createApp(), createApp({ id: 'app-2', name: 'Disabled app', status: 'disabled' })]
    const startedAt = '2026-11-12T12:00:00Z'
    const screen = await renderRecents(<ContinueWork apps={apps} />, apps, true, role, 'CLOUD', {
      status: 'open',
      can_confirm: true,
      adjustment_id: 'adjustment-1',
      window_started_at: startedAt,
      deadline_at: '2026-11-19T12:00:00Z',
      limit: 1,
      active_count: 1,
      disabled_count: 1,
      total_count: 2,
      selected_app_ids: ['app-1'],
      selected_agent_ids: [],
      candidates: apps.map(({ id, name, mode, status }) => ({
        id,
        name,
        kind: 'app',
        mode,
        status,
        enabled: status === 'normal',
        created_at: startedAt,
        updated_at: startedAt,
        icon_url: null,
      })),
    })
    await screen.getByRole('button', { name: 'Disabled app Chatbot' }).click()
    const dialog = screen.getByRole('dialog', { name: appMessages['studio.planLocked.title'] })
    await expect.element(dialog.getByRole('button', { name: 'Upgrade' })).toBeVisible()
    const choose = dialog.getByRole('button', { name: 'Choose apps to keep' })
    await expect.poll(() => choose.elements().length).toBe(Number(role === 'owner'))
    if (role === 'admin') return
    await expect.element(dialog.getByText(/by November 18/)).toBeVisible()
    await choose.click()
    const selection = screen.getByRole('dialog', { name: 'Choose apps to keep' })
    await expect.element(selection.getByRole('checkbox', { name: /Disabled app/ })).toBeDisabled()
    await selection.getByRole('button', { name: 'Close' }).click()
    await expect.element(choose).toHaveFocus()
  },
)

it('prefetches app detail on sustained hover or focus and skips preview-only recent apps', async () => {
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app: appMessages, common, explore } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const fake = installFakeApi({
    console: {
      apps: {
        byAppId: {
          get: ({ params }) => createAppDetailFixture({ id: params.app_id, name: 'Continue App' }),
        },
      },
    },
  })
  onTestFinished(fake)

  const { queryClient, wrapper: Providers } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: ['app.create_and_management'],
    systemFeatures: { rbac_enabled: true },
  })
  const screen = await render(
    <Providers>
      <I18nextProvider i18n={i18n}>
        <div style={{ width: 400 }}>
          <ContinueWorkItem app={createApp({ id: TEST_APP_ID })} />
          <ContinueWorkItem
            app={createApp({
              id: '019a0000-0000-7000-8000-000000000002',
              name: 'Preview App',
              permission_keys: [AppACLPermission.Preview],
            })}
          />
        </div>
        <AppToaster />
      </I18nextProvider>
    </Providers>,
  )

  const link = screen.getByRole('link', { name: 'Continue App Chatbot', exact: true })
  const previewButton = screen.getByRole('button', { name: 'Preview App Chatbot', exact: true })
  const expectedKey = consoleQuery.apps.byAppId.get.queryKey({
    input: { params: { app_id: TEST_APP_ID } },
  })

  // Fast sweep across the card fires 0 requests.
  link.element().dispatchEvent(new PointerEvent('pointerenter', { bubbles: true }))
  link.element().dispatchEvent(new PointerEvent('pointerleave', { bubbles: true }))
  await new Promise((resolve) => setTimeout(resolve, 180))
  expect(fake.console.apps.byAppId.get).not.toHaveBeenCalled()

  // Sustained hover populates the exact appDetail cache key.
  await link.hover()
  await expect.poll(() => fake.console.apps.byAppId.get.mock.calls.length).toBe(1)
  await expect.poll(() => queryClient.getQueryData(expectedKey)).toMatchObject({ id: TEST_APP_ID })

  // Repeat hover within staleTime triggers 0 extra network requests.
  await previewButton.hover()
  await link.hover()
  await new Promise((resolve) => setTimeout(resolve, 180))
  expect(fake.console.apps.byAppId.get).toHaveBeenCalledTimes(1)

  // Preview-only card hover/focus must trigger 0 prefetch requests.
  previewButton.element().focus()
  await previewButton.hover()
  await new Promise((resolve) => setTimeout(resolve, 180))
  expect(fake.console.apps.byAppId.get).toHaveBeenCalledTimes(1)
})
