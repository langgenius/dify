import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { consoleClient } from '@/service/console'
import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { zAppPagination, zPostAppsImportsResponse } from '@dify/contracts/api/console/apps/zod.gen'
import { createInstance } from 'i18next'
import { NuqsAdapter } from 'nuqs/adapters/react'
import { act } from 'react'
import { I18nextProvider } from 'react-i18next'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import appMessages from '@/i18n/locales/en-US/app.json'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import difyBuilder from '@/i18n/locales/en-US/dify-builder.json'
import navigation from '@/i18n/locales/en-US/navigation.json'
import time from '@/i18n/locales/en-US/time.json'
import { consoleQuery } from '@/service/console'
import { autoAvatarLibraryRoutes } from '@/test/auto-avatar'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { createFeaturesFixture } from '@/test/console/features-fixture'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { QueryClientTestProvider } from '@/test/console/query-provider'
import { createDeferred } from '@/test/deferred'
import { apiError, installFakeApi } from '@/test/fake-api'
import { createAppDetailFixture, unavailableAppRetentionAdjustment } from '@/test/fixtures/app'
import { createTestNavigation } from '@/test/next-navigation'
import { List } from '../list'

const api = vi.hoisted(() => ({
  create: vi.fn<typeof consoleClient.apps.post>(),
  import: vi.fn<typeof consoleClient.apps.imports.post>(),
  features: vi.fn<typeof consoleClient.features.get>(),
}))

vi.unmock('react-i18next')
vi.mock('@/utils/create-app-tracking', () => ({ trackCreateApp: vi.fn() }))

const testPageUrl = window.location.href
const currentUrl = () => `${window.location.pathname}${window.location.search}`
afterEach(() => window.history.replaceState(null, '', testPageUrl))

// The list renders behind the page the user came from, so Back can be checked against it.
async function setup(
  listUrl: string,
  {
    features = {},
    systemFeatures,
    currentWorkspace = { role: 'owner' },
    apps = [],
    starredApps = [],
  }: Pick<ConsoleQueryTestOptions, 'features' | 'systemFeatures' | 'currentWorkspace'> & {
    apps?: AppPartial[]
    starredApps?: AppPartial[]
  } = {},
) {
  await page.viewport(1280, 800)
  window.history.replaceState(null, '', '/previous-page')
  window.history.pushState(null, '', listUrl)
  const noApps = zAppPagination.parse({ data: [], page: 1, limit: 30, has_more: false, total: 0 })
  const appPage = { ...noApps, data: apps, total: apps.length }
  api.create
    .mockReset()
    .mockImplementation(async ({ body }) =>
      createAppDetailFixture({ id: 'created-app', mode: body.mode, maintainer: 'user-1' }),
    )
  api.features.mockReset().mockResolvedValue(createFeaturesFixture(features ?? undefined))
  onTestFinished(
    installFakeApi({
      routes: autoAvatarLibraryRoutes(),
      console: {
        apps: {
          get: () => appPage,
          post: ({ body }) => api.create({ body }),
          imports: { post: ({ body }) => api.import({ body }) },
          starred: { get: () => ({ ...noApps, data: starredApps, total: starredApps.length }) },
          byAppId: {
            get: ({ params }) => createAppDetailFixture({ id: params.app_id }),
          },
        },
        billing: {
          appRetentionAdjustment: {
            get: () => unavailableAppRetentionAdjustment,
          },
        },
        explore: { apps: { get: () => ({ recommended_apps: [], categories: [] }) } },
        features: { get: () => api.features() },
        files: {
          upload: {
            post: ({ body }) => ({
              id: '00000000-0000-4000-8000-00000000c1c2',
              name: body.file instanceof File ? body.file.name : 'app-icon.png',
              size: body.file.size,
            }),
          },
        },
        tags: { get: () => [] },
        workspaces: {
          current: {
            defaultModel: { get: () => ({ data: null }) },
            members: { get: () => ({ accounts: [] }) },
            models: { modelTypes: { byModelType: { get: () => ({ data: [] }) } } },
          },
        },
      },
    }),
  )
  const i18n = createInstance()
  await i18n.init({
    lng: 'en-US',
    resources: { 'en-US': { app: appMessages, billing, common, difyBuilder, navigation, time } },
    keySeparator: false,
    interpolation: { escapeValue: false },
  })
  const { queryClient } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: ['app.create_and_management', 'app.tag.manage'],
    features,
    currentWorkspace,
    systemFeatures: { rbac_enabled: true, enable_learn_app: false, ...systemFeatures },
  })
  const { NavigationProvider, router } = createTestNavigation({ url: listUrl })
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
  return { screen, goBack, queryClient, router }
}

it('returns to the list in one Back step after closing a dialog that Forward reopened', async () => {
  const { screen, goBack } = await setup('/apps?category=workflow')
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: 'Create from Blank' }).click()
  const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
  await expect.element(blank.getByRole('textbox', { name: 'App name' })).toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?category=workflow&create=blank')
  expect(api.create).not.toHaveBeenCalled()

  await blank.getByRole('button', { name: 'No ideas? Check out our templates' }).click()
  const templates = screen.getByRole('dialog', { name: 'Create from Template' })
  await expect.element(templates).toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?category=workflow&create=template')

  await expect.element(templates.getByRole('button', { name: 'Close' })).toHaveFocus()
  const categories = templates.getByText('BY CATEGORIES', { exact: true })
  const createFromBlank = templates.getByRole('button', { name: 'Create from Blank' })
  await expect.element(categories).toBeVisible()
  await expect.element(createFromBlank).toBeVisible()
  expect(createFromBlank.element().getBoundingClientRect().top).toBeGreaterThanOrEqual(
    categories.element().getBoundingClientRect().bottom,
  )
  await createFromBlank.click()
  await expect.element(blank.getByRole('heading', { name: 'Workflow', level: 4 })).toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?category=workflow&create=blank')

  await userEvent.keyboard('{Escape}')
  await expect.element(blank).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?category=workflow')

  window.history.forward()
  await expect.element(blank).toBeVisible()
  await userEvent.keyboard('{Escape}')
  await expect.element(blank).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?category=workflow')

  await goBack('/previous-page')
})

it('keeps the import dialog mounted through its exit transition', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { screen } = await setup('/apps')
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: /Import App/ }).click()
  const dialog = screen.getByRole('dialog', { name: 'Import App' })
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const exitStarted = vi.fn()
  popup.addEventListener('transitionstart', (event) => {
    if (event.target === popup && popup.hasAttribute('data-ending-style')) exitStarted()
  })

  await userEvent.keyboard('{Escape}')

  await expect.poll(() => exitStarted.mock.calls.length).toBeGreaterThan(0)
  await expect.element(dialog).not.toBeInTheDocument()
})

it('submits the import shortcut while focus rests on the dialog itself', async () => {
  const { screen } = await setup('/apps')
  api.import
    .mockReset()
    .mockResolvedValue(
      zPostAppsImportsResponse.parse({ id: 'import-1', status: 'failed', error: 'Not a DSL' }),
    )
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: /Import App/ }).click()
  const dialog = screen.getByRole('dialog', { name: 'Import App' })
  await dialog.getByRole('tab', { name: 'From URL' }).click()
  await dialog.getByRole('textbox').fill('https://example.com/app.yml')
  await dialog.getByRole('heading', { name: 'Import App' }).click()
  await expect.element(dialog).toHaveFocus()

  const mod = navigator.platform.includes('Mac') ? 'Meta' : 'Control'
  await userEvent.keyboard(`{${mod}>}{Enter}{/${mod}}`)

  await expect
    .poll(() => api.import.mock.calls)
    .toEqual([
      [
        {
          body: {
            mode: 'yaml-url',
            yaml_url: 'https://example.com/app.yml',
            list_mode: 'all',
          },
        },
      ],
    ])
})

it('closes a creation dialog when browser Back leaves its entry', async () => {
  const { screen, goBack } = await setup('/apps')
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: 'Create from Template' }).click()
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
    const { screen, goBack } = await setup(`/apps?category=chat&create=blank&mode=${mode}`)
    const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
    // Both type cards are always visible; the preview heading reflects the actual selection.
    await expect.element(blank.getByRole('heading', { name: selectedType, level: 4 })).toBeVisible()
    await expect
      .element(blank.getByRole('heading', { name: otherType, level: 4 }))
      .not.toBeInTheDocument()
    expect(api.create).not.toHaveBeenCalled()

    await userEvent.keyboard('{Escape}')
    await expect.element(blank).not.toBeInTheDocument()
    await expect.poll(currentUrl).toBe('/apps?category=chat')
    await goBack('/previous-page')
  },
)

const withCloudAppQuota = (size: number, limit: number) => ({
  features: { apps: { size, limit } },
  systemFeatures: { deployment_edition: 'CLOUD' as const },
})

it.each([1, 5])('offers pricing when usage exceeds the shared limit of %i', async (limit) => {
  const { screen } = await setup('/apps', withCloudAppQuota(7, limit))
  await expect.element(screen.getByText('Active app and agent limit reached')).toBeVisible()
  await expect
    .element(screen.getByText(`Your plan allows up to ${limit} active apps and agents combined.`))
    .toBeVisible()
  await expect.element(screen.getByText('Some apps are disabled.')).not.toBeInTheDocument()
  await screen.getByRole('button', { name: 'Upgrade', exact: true }).click()
  await expect.poll(currentUrl).toBe('/apps?pricing=open')
})

it.each([true, false])(
  'applies workspace upgrade permission %s above quota',
  async (canUpgrade) => {
    const { screen } = await setup('/apps', {
      ...withCloudAppQuota(7, 5),
      currentWorkspace: { role: canUpgrade ? 'owner' : 'editor' },
    })
    await expect.element(screen.getByText('Active app and agent limit reached')).toBeVisible()
    const upgrade = screen.getByRole('button', { name: 'Upgrade', exact: true })
    await expect.poll(() => upgrade.elements().length).toBe(Number(canUpgrade))

    await screen.getByRole('button', { name: 'Create', exact: true }).click()
    const dialog = screen.getByRole('dialog', { name: 'Active app and agent limit reached' })
    await expect.element(dialog).toBeVisible()
    const dialogUpgrade = dialog.getByRole('button', { name: 'Upgrade plan' })
    await expect.poll(() => dialogUpgrade.elements().length).toBe(Number(canUpgrade))
    await expect
      .element(dialog)
      .toHaveAccessibleDescription(
        canUpgrade
          ? 'Your plan allows up to 5 active apps and agents combined.'
          : 'Your plan allows up to 5 active apps and agents combined. Ask the workspace owner or an admin to upgrade the plan.',
      )
  },
)

it('opens the upgrade dialog at the app limit without creating an app', async () => {
  const { screen } = await setup('/apps', withCloudAppQuota(5, 5))
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  const dialog = screen.getByRole('dialog', { name: 'Active app and agent limit reached' })
  await expect.element(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Upgrade plan' }).click()
  await expect.element(dialog).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?pricing=open')
})

it('replaces a direct creation link with the app limit dialog at quota', async () => {
  const { screen } = await setup('/apps?create=blank', withCloudAppQuota(5, 5))
  const dialog = screen.getByRole('dialog', { name: 'Active app and agent limit reached' })
  await expect.element(dialog).toBeVisible()
  await expect
    .element(screen.getByRole('dialog', { name: 'Create from Blank' }))
    .not.toBeInTheDocument()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect.poll(currentUrl).toBe('/apps')
})

it('ignores dropped app files while Studio creation is at quota', async () => {
  const { screen } = await setup('/apps', withCloudAppQuota(5, 5))
  const create = screen.getByRole('button', { name: 'Create', exact: true })
  await expect.element(create).toHaveAttribute('aria-haspopup', 'dialog')
  const studio = screen.getByRole('region', { name: 'Studio' }).element()
  const dataTransfer = new DataTransfer()
  dataTransfer.items.add(new File(['kind: app'], 'app.yaml', { type: 'application/yaml' }))
  act(() => {
    studio.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer }))
  })
  await expect
    .element(screen.getByRole('dialog', { name: /Import App|Active app and agent limit reached/ }))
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
      'This app is unavailable due to plan limits. Ask the workspace owner or an admin to upgrade the plan.',
  },
])(
  'opens the API-disabled app and starred-app dialogs with upgrade permission $canUpgrade',
  async ({ canUpgrade, description }) => {
    const { screen } = await setup('/apps', {
      ...withCloudAppQuota(2, 5),
      currentWorkspace: { role: canUpgrade ? 'owner' : 'editor' },
      apps: [
        {
          ...createAppDetailFixture({
            id: '00000000-0000-4000-8000-000000000002',
            name: 'Available app',
          }),
          status: 'normal',
        },
        {
          ...createAppDetailFixture({
            id: '00000000-0000-4000-8000-000000000001',
            name: 'Locked app',
          }),
          status: 'disabled',
        },
      ],
      starredApps: [
        {
          ...createAppDetailFixture({
            id: '00000000-0000-4000-8000-000000000003',
            name: 'Locked starred app',
          }),
          status: 'disabled',
        },
      ],
    })
    const addTags = screen.getByRole('combobox', { name: 'Add tags: Locked app' })
    await expect.element(addTags).toBeEnabled()
    for (const name of ['Locked app', 'Locked starred app']) {
      const lockedApp = screen.getByRole('button', { name, exact: true })
      await lockedApp.click()
      const dialog = screen.getByRole('dialog', { name: 'This app is unavailable' })
      await expect.element(dialog).toHaveAccessibleDescription(description)
      const upgrade = dialog.getByRole('button', { name: 'Upgrade', exact: true })
      await expect.poll(() => upgrade.elements().length).toBe(Number(canUpgrade))
      await dialog.getByRole('button', { name: 'Close' }).click()
      await expect.element(lockedApp).toHaveFocus()
    }
    await expect.element(screen.getByRole('link', { name: 'Available app' })).toBeVisible()
  },
)

it('switches from a linked blank dialog to templates in the same history entry', async () => {
  const { screen, goBack } = await setup('/apps?category=workflow&create=blank')
  const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
  await blank.getByRole('button', { name: 'No ideas? Check out our templates' }).click()
  const templates = screen.getByRole('dialog', { name: 'Create from Template' })
  await expect.element(templates).toBeVisible()
  await expect.poll(currentUrl).toBe('/apps?category=workflow&create=template')

  await userEvent.keyboard('{Escape}')
  await expect.element(templates).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?category=workflow')
  await goBack('/previous-page')
})

it('uses the Builder blank form on a direct link when Builder is enabled', async () => {
  const { screen, router } = await setup('/apps?create=blank&mode=workflow', {
    features: { dify_builder_enabled: true },
  })
  const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
  await expect.element(blank.getByRole('combobox', { name: 'Types' })).toHaveTextContent('Workflow')
  await blank.getByRole('combobox', { name: 'Types' }).click()
  await screen.getByRole('option', { name: 'Chatbot' }).click()
  await blank.getByRole('textbox', { name: 'App name' }).fill('Linked workflow')
  expect(api.create).not.toHaveBeenCalled()
  await blank.getByRole('button', { name: /^Create\b/ }).click()

  await expect.poll(() => router.push.mock.lastCall).toEqual(['/app/created-app/configuration'])
  expect(api.create).toHaveBeenCalledExactlyOnceWith({
    body: expect.objectContaining({
      mode: 'chat',
      name: 'Linked workflow',
      icon_type: 'image',
      icon: '00000000-0000-4000-8000-00000000c1c2',
    }),
  })
  await expect.element(blank).toBeVisible()
})

it('closes the linked Builder blank form and clears its creation parameters', async () => {
  const { screen, goBack } = await setup('/apps?category=chat&create=blank&mode=workflow', {
    features: { dify_builder_enabled: true },
  })
  const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
  await blank.getByRole('button', { name: 'Cancel' }).click()
  await expect.element(blank).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?category=chat')
  expect(api.create).not.toHaveBeenCalled()
  await goBack('/previous-page')
})

it('keeps the Builder starter open on transient feature refetch errors and switches to the original menu when the flag is disabled', async () => {
  const { screen, queryClient } = await setup('/apps?category=workflow', {
    features: { dify_builder_enabled: true },
  })
  const create = screen.getByRole('button', { name: 'Create', exact: true })
  await create.click()
  await screen.getByRole('menuitem', { name: 'Workflow' }).click()
  const starter = screen.getByRole('dialog', { name: 'Build your next workflow' })
  const textbox = starter.getByRole('textbox')
  await expect.element(textbox).toBeVisible()
  await textbox.fill('Keep my draft prompt')
  expect(api.create).not.toHaveBeenCalled()

  const message = 'Features unavailable'
  const reportError = console.error.bind(console)
  const consoleError = vi.spyOn(console, 'error').mockImplementation((...args: unknown[]) => {
    if (!args.some((arg) => arg instanceof Error && arg.message === message)) reportError(...args)
  })
  onTestFinished(() => consoleError.mockRestore())
  api.features.mockRejectedValue(apiError({ status: 500, message }))
  await queryClient.invalidateQueries({ queryKey: consoleQuery.features.get.queryKey() })

  await expect.element(starter).toBeVisible()
  await expect.element(textbox).toHaveValue('Keep my draft prompt')

  api.features.mockResolvedValue(createFeaturesFixture({ dify_builder_enabled: false }))
  await queryClient.invalidateQueries({ queryKey: consoleQuery.features.get.queryKey() })

  await expect.element(starter).not.toBeInTheDocument()
  await create.click()
  await screen.getByRole('menuitem', { name: 'Create from Blank' }).click()
  await expect.element(screen.getByRole('dialog', { name: 'Create from Blank' })).toBeVisible()
  expect(api.create).not.toHaveBeenCalled()
})

it('opens the Chatflow starter from the Builder first empty state', async () => {
  const { screen } = await setup('/apps', { features: { dify_builder_enabled: true } })
  await screen.getByRole('button', { name: /^Chatflow\b/ }).click()
  await expect
    .element(screen.getByRole('dialog', { name: 'Build your next chatflow' }).getByRole('textbox'))
    .toBeVisible()
  expect(api.create).not.toHaveBeenCalled()
})

it('uses the Builder prompt to name the app in its creation request', async () => {
  const { screen, router } = await setup('/apps', { features: { dify_builder_enabled: true } })
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: 'Workflow' }).click()
  const starter = screen.getByRole('dialog', { name: 'Build your next workflow' })
  await starter.getByRole('textbox').fill('请帮我生成一个工单摘要。按优先级分组。')
  await starter.getByRole('button', { name: 'Send', exact: true }).click()

  await expect.poll(() => router.push.mock.lastCall).toEqual(['/app/created-app/workflow'])
  expect(api.create).toHaveBeenCalledExactlyOnceWith({
    body: expect.objectContaining({ mode: 'workflow', name: '工单摘要' }),
  })
  await expect.element(starter).not.toBeInTheDocument()
})

it('keeps the Builder starter open on Escape while its app is being created', async () => {
  const { screen, router } = await setup('/apps', { features: { dify_builder_enabled: true } })
  const created = createDeferred<Awaited<ReturnType<typeof consoleClient.apps.post>>>()
  api.create.mockReturnValue(created.promise)
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: 'Workflow' }).click()
  const starter = screen.getByRole('dialog', { name: 'Build your next workflow' })
  await starter.getByRole('textbox').fill('Summarize tickets')
  await starter.getByRole('button', { name: 'Send', exact: true }).click()
  await expect.poll(() => api.create.mock.calls.length).toBe(1)

  await userEvent.keyboard('{Escape}')
  await expect.element(starter).toBeVisible()

  created.resolve(
    createAppDetailFixture({ id: 'created-app', mode: 'workflow', maintainer: 'user-1' }),
  )
  await expect.poll(() => router.push.mock.lastCall).toEqual(['/app/created-app/workflow'])
  await expect.element(starter).not.toBeInTheDocument()
})

it('closes the Builder starter and opens templates from its template entry', async () => {
  const { screen } = await setup('/apps', { features: { dify_builder_enabled: true } })
  await screen.getByRole('button', { name: 'Create', exact: true }).click()
  await screen.getByRole('menuitem', { name: 'Workflow' }).click()
  const starter = screen.getByRole('dialog', { name: 'Build your next workflow' })
  await expect.element(starter).toBeVisible()

  await starter.getByRole('button', { name: /^Start from a template/ }).click()
  await expect.element(starter).not.toBeInTheDocument()
  await expect.poll(currentUrl).toBe('/apps?create=template')
  await expect.element(screen.getByRole('dialog', { name: 'Create from Template' })).toBeVisible()
})

it('shows the plan-limit contact prompt when an editor opens a direct creation link at quota', async () => {
  const { screen } = await setup('/apps?create=blank', {
    features: {
      apps: { size: 10, limit: 10 },
      billing: { subscription: { plan: 'team' } },
    },
    currentWorkspace: { role: 'editor' },
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  const dialog = screen.getByRole('dialog', { name: 'Active app and agent limit reached' })
  await expect
    .element(dialog)
    .toHaveAccessibleDescription(
      'Your plan allows up to 10 active apps and agents combined. Ask the workspace owner or an admin to upgrade the plan.',
    )
  await expect.element(dialog.getByRole('button', { name: 'Upgrade plan' })).not.toBeInTheDocument()
  await expect
    .element(screen.getByRole('dialog', { name: 'Create from Blank' }))
    .not.toBeInTheDocument()
  expect(api.create).not.toHaveBeenCalled()
})

it('focuses Close and requires the creation shortcut to submit from the original name field', async () => {
  const { screen, router } = await setup('/apps?create=blank&mode=workflow')
  const blank = screen.getByRole('dialog', { name: 'Create from Blank' })
  await expect.element(blank.getByRole('button', { name: 'Close' })).toHaveFocus()
  await blank.getByRole('textbox', { name: 'App name' }).fill('Named workflow')

  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] })
  try {
    await userEvent.keyboard('{Enter}')
    await vi.advanceTimersByTimeAsync(300)
    expect(api.create).not.toHaveBeenCalled()
  } finally {
    vi.useRealTimers()
  }

  const modifier = navigator.platform.startsWith('Mac') ? 'Meta' : 'Control'
  await userEvent.keyboard(`{${modifier}>}{Enter}{/${modifier}}`)
  await expect.poll(() => router.push.mock.lastCall).toEqual(['/app/created-app/workflow'])
  expect(api.create).toHaveBeenCalledExactlyOnceWith({
    body: expect.objectContaining({ mode: 'workflow', name: 'Named workflow' }),
  })
})
