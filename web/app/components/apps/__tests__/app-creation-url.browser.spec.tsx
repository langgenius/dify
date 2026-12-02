import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { GetFeaturesResponse } from '@dify/contracts/api/console/features/types.gen'
import { zAppPagination } from '@dify/contracts/api/console/apps/zod.gen'
import { createInstance } from 'i18next'
import { NuqsAdapter } from 'nuqs/adapters/react'
import { act } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import appMessages from '@/i18n/locales/en-US/app.json'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import time from '@/i18n/locales/en-US/time.json'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { installFakeApi } from '@/test/fake-api'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { List } from '../list'

vi.unmock('react-i18next')

// TODO(subscription-downgrade-preview): Replace preview cases with real downgrade and permission responses.
const preview = vi.hoisted(() => ({
  enabled: false,
  canUpgrade: undefined as boolean | undefined,
  disableFirstApp: false,
}))
// boundary: Each scenario configures the local preview independently of the checked-in default.
vi.mock(import('@/features/subscription-downgrade/preview-config'), () => ({
  subscriptionDowngradePreview: preview,
}))

beforeEach(() => {
  preview.enabled = false
  preview.canUpgrade = undefined
  preview.disableFirstApp = false
})
const testPageUrl = window.location.href
const currentUrl = () => `${window.location.pathname}${window.location.search}`
afterEach(() => window.history.replaceState(null, '', testPageUrl))

// The list renders behind the page the user came from, so Back can be checked against it.
async function setup(
  listUrl: string,
  quota?: GetFeaturesResponse['apps'],
  apps: AppPartial[] = [],
) {
  await page.viewport(1280, 800)
  window.history.replaceState(null, '', '/previous-page')
  window.history.pushState(null, '', listUrl)
  const noApps = zAppPagination.parse({ data: [], page: 1, limit: 30, has_more: false, total: 0 })
  const appPage = { ...noApps, data: apps, total: apps.length }
  onTestFinished(
    installFakeApi({
      console: {
        apps: { get: () => appPage, starred: { get: () => noApps } },
        explore: { apps: { get: () => ({ recommended_apps: [], categories: [] }) } },
        features: { get: () => createFeaturesFixture(quota ? { apps: quota } : {}) },
        tags: { get: () => [] },
        workspaces: { current: { members: { get: () => ({ accounts: [] }) } } },
      },
    }),
  )
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app: appMessages, billing, common, navigation, time } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: ['app.create_and_management', 'app.tag.manage'],
    features: quota ? { apps: quota } : {},
    currentWorkspace: { role: 'owner' },
    systemFeatures: {
      deployment_edition: quota ? 'CLOUD' : 'COMMUNITY',
      rbac_enabled: true,
      enable_learn_app: false,
    },
  })
  const { NavigationProvider } = createTestNavigation({ url: listUrl })
  const screen = await render(
    <NavigationProvider>
      <QueryClientTestProvider queryClient={queryClient}>
        <NuqsAdapter>
          <I18nextProvider i18n={i18n}>
            <div className="flex h-screen flex-col">
              <List />
            </div>
          </I18nextProvider>
        </NuqsAdapter>
      </QueryClientTestProvider>
    </NavigationProvider>,
  )
  const goBack = async (url: string) => {
    window.history.back()
    await expect.poll(currentUrl).toBe(url)
  }
  return { screen, goBack }
}

it('returns to the list in one Back step after closing a dialog that Forward reopened', async () => {
  const { screen, goBack } = await setup('/apps?category=workflow')
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: /Create from Blank/ }).click()
  const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
  await expect.element(blank).toBeVisible()
  // The selected category picks the default type without being copied into the URL.
  await expect.element(blank.getByRole('heading', { name: 'Workflow', level: 4 })).toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?category=workflow&create=blank')

  await blank.getByRole('button', { name: 'No ideas? Check out our templates' }).click()
  const templates = screen.getByRole('dialog', { name: 'Create from Template' })
  await expect.element(templates).toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?category=workflow&create=template')

  await userEvent.keyboard('{Escape}')
  await expect.element(templates).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?category=workflow')

  window.history.forward()
  await expect.element(templates).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(templates).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?category=workflow')

  await goBack('/previous-page')
})

it('closes a creation dialog when browser Back leaves its entry', async () => {
  const { screen, goBack } = await setup('/apps')
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: /Create from Template/ }).click()
  const templates = screen.getByRole('dialog', { name: 'Create from Template' })
  await expect.element(templates).toBeVisible()

  await goBack('/apps')
  await expect.element(templates).not.toBeInTheDocument()
})

it.each([
  { mode: 'workflow', selectedType: 'Workflow', otherType: 'Chatflow' },
  { mode: 'advanced-chat', selectedType: 'Chatflow', otherType: 'Workflow' },
])(
  'preselects $selectedType from a creation link and closes in place, keeping Back to the previous page',
  async ({ mode, selectedType, otherType }) => {
    const { screen, goBack } = await setup(`/apps?create=blank&mode=${mode}`)
    const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
    // Both type cards are always visible; the preview heading reflects the actual selection.
    await expect.element(blank.getByRole('heading', { name: selectedType, level: 4 })).toBeVisible()
    await expect
      .element(blank.getByRole('heading', { name: otherType, level: 4 }))
      .not.toBeInTheDocument()

    await userEvent.keyboard('{Escape}')
    await expect.element(blank).not.toBeInTheDocument()
    await expect.poll(currentUrl).toBe('/apps')
    await goBack('/previous-page')
  },
)

it('offers pricing to the workspace owner when usage exceeds the app limit', async () => {
  preview.canUpgrade = false
  const { screen } = await setup('/apps', { size: 7, limit: 5 })
  await expect.element(screen.getByText('Active app limit reached')).toBeVisible()
  await expect.element(screen.getByText('Some apps are disabled.')).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Upgrade', exact: true }).click()
  await expect.poll(currentUrl).toBe('/apps?pricing=open')
})

it.each([true, false])(
  'applies the preview upgrade permission %s below quota',
  async (canUpgrade) => {
    preview.enabled = true
    preview.canUpgrade = canUpgrade
    const { screen } = await setup('/apps', { size: 2, limit: 5 })
    await expect.element(screen.getByText('Active app limit reached')).toBeVisible()
    const upgrade = screen.getByRole('button', { name: 'Upgrade', exact: true })
    if (canUpgrade) {
      await expect.element(upgrade).toBeEnabled()
    } else {
      await expect.element(upgrade).not.toBeInTheDocument()
    }

    await screen.getByRole('button', { name: 'Create', exact: true }).click()
    const dialog = screen.getByRole('dialog', { name: 'App limit reached' })
    await expect.element(dialog).toBeVisible()
    const dialogUpgrade = dialog.getByRole('button', { name: 'Upgrade plan' })
    if (canUpgrade) await expect.element(dialogUpgrade).toBeVisible()
    else {
      await expect.element(dialogUpgrade).not.toBeInTheDocument()
      await expect
        .element(dialog)
        .toHaveAccessibleDescription('Contact workspace owner or an admin to upgrade plan')
    }
  },
)

it('opens the upgrade dialog at the app limit without creating an app', async () => {
  const { screen } = await setup('/apps', { size: 5, limit: 5 })
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  const dialog = screen.getByRole('dialog', { name: 'App limit reached' })
  await expect.element(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Upgrade plan' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?pricing=open')
})

it('replaces a direct creation link with the app limit dialog at quota', async () => {
  const { screen } = await setup('/apps?create=blank', { size: 5, limit: 5 })
  const dialog = screen.getByRole('dialog', { name: 'App limit reached' })
  await expect.element(dialog).toBeVisible()
  await expect
    .element(screen.getByRole('dialog', { name: 'Create from Blank' }))
    .not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect.poll(currentUrl).toBe('/apps')
})

it('ignores dropped app files while Studio creation is at quota', async () => {
  const { screen } = await setup('/apps', { size: 5, limit: 5 })
  const create = screen.getByRole('button', { name: 'Create', exact: true })
  await expect.element(create).toHaveAttribute('aria-haspopup', 'dialog')
  const studio = screen.getByRole('region', { name: 'Studio' }).element()
  const dataTransfer = new DataTransfer()
  dataTransfer.items.add(new File(['kind: app'], 'app.yaml', { type: 'application/yaml' }))
  await act(() => {
    studio.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer }))
  })
  await expect
    .element(screen.getByRole('dialog', { name: /Import App|App limit reached/ }))
    .not.toBeInTheDocument()
})

it.each([
  {
    canUpgrade: true,
    description: 'This app is unavailable due to plan limits. Upgrade your plan to restore access.',
  },
  {
    canUpgrade: false,
    description:
      'This app is unavailable due to plan limits. Contact workspace owner or an admin to upgrade plan',
  },
])(
  'opens the locked app dialog from the tag area with upgrade permission $canUpgrade',
  async ({ canUpgrade, description }) => {
    preview.enabled = true
    preview.canUpgrade = canUpgrade
    preview.disableFirstApp = true
    const { screen } = await setup('/apps', { size: 2, limit: 5 }, [
      createAppDetailFixture({ id: '00000000-0000-4000-8000-000000000001', name: 'Locked app' }),
      createAppDetailFixture({ id: '00000000-0000-4000-8000-000000000002', name: 'Available app' }),
    ])
    const lockedApp = screen.getByRole('button', { name: 'Locked app' })
    const addTags = screen.getByRole('combobox', { name: 'Add tags: Locked app' })
    await expect.element(addTags).toBeDisabled()
    const cardRect = lockedApp.element().getBoundingClientRect()
    const tagRect = addTags.element().getBoundingClientRect()
    await lockedApp.click({
      position: {
        x: tagRect.left + tagRect.width / 2 - cardRect.left,
        y: tagRect.top + tagRect.height / 2 - cardRect.top,
      },
    })
    const dialog = screen.getByRole('dialog', { name: 'This app is unavailable' })
    await expect.element(dialog).toHaveAccessibleDescription(description)
    const upgrade = dialog.getByRole('button', { name: 'Upgrade', exact: true })
    if (canUpgrade) await expect.element(upgrade).toBeVisible()
    else await expect.element(upgrade).not.toBeInTheDocument()
    await dialog.getByRole('button', { name: 'Close' }).click()
    await expect.element(lockedApp).toHaveFocus()
    await expect.element(screen.getByRole('link', { name: 'Available app' })).toBeVisible()
  },
)
