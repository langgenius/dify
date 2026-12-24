import type { PluginInstallTaskStartResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { Plugin } from '@/app/components/plugins/types'
import { useEffect, useState } from 'react'
import { page, userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import {
  createPluginInstallPermissionStore,
  PluginInstallPermissionContext,
} from '@/app/components/plugins/install-plugin/hooks/use-plugin-install-permission'
import ProviderCard from '@/app/components/plugins/provider-card'
import { marketplaceLinks } from '@/features/marketplace/links'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { installFakeApi } from '@/test/fake-api'
import { createMarketplacePluginFixture, createPluginEntity } from '@/test/fixtures/plugin'
import List from '../index'

// boundary: the remote iframe document stays local; dialogs and requests remain real.
vi.mock('@/features/marketplace/links', async (importOriginal) => {
  const { localMarketplaceFrameLinks } = await import('@/test/marketplace-frame-links')
  return localMarketplaceFrameLinks(
    await importOriginal<typeof import('@/features/marketplace/links')>(),
  )
})

// A contract-valid manifest for the marketplace package the installer reads.
const manifest = {
  author: 'Dify',
  category: 'tool' as const,
  created_at: '2026-06-01T00:00:00Z',
  description: { en_US: 'Plugin description' },
  icon: 'icon.svg',
  label: { en_US: 'Plugin label' },
  meta: { version: '1.0.0' },
  name: 'plugin-entity',
  plugins: {},
  resource: { memory: 0 },
  tags: [],
  version: '1.0.0',
}
const startedInstallation = {
  all_installed: false,
  task_id: 'task-a',
  task: {
    completed_plugins: 0,
    created_at: '2026-06-01T00:00:00Z',
    id: 'task-a',
    plugins: [],
    status: 'running' as const,
    total_plugins: 1,
    updated_at: '2026-06-01T00:00:00Z',
  },
}
const createPlugin = (name: string) =>
  createMarketplacePluginFixture({ plugin_id: `dify/${name}`, name, label: { en_US: name } })
const pluginA = createPlugin('plugin-a')
const pluginB = createPlugin('plugin-b')
const installerTitle = 'plugin.installModal.installPlugin'

const providerCard = (plugin: Plugin) => (
  <ProviderCard key={plugin.plugin_id} marketplace={marketplaceLinks} payload={plugin} />
)

function RefreshableList({
  cardRender,
  refreshed,
}: {
  cardRender?: typeof providerCard
  refreshed: Plugin[]
}) {
  const [plugins, setPlugins] = useState([pluginA, pluginB])
  useEffect(() => {
    const refresh = () => setPlugins(refreshed)
    window.addEventListener('test:refresh-list', refresh)
    return () => window.removeEventListener('test:refresh-list', refresh)
  }, [refreshed])
  return (
    <List
      cardRender={cardRender}
      marketplaceCollections={[]}
      marketplaceCollectionPluginsMap={{}}
      plugins={plugins}
      showInstallButton
    />
  )
}

type Responses = {
  cardRender?: typeof providerCard
  install?: () => Promise<PluginInstallTaskStartResponse>
  installedPlugins?: () => Promise<{ plugins: ReturnType<typeof createPluginEntity>[] }>
}

async function renderList({
  cardRender,
  install = async () => startedInstallation,
  installedPlugins = async () => ({ plugins: [] }),
}: Responses = {}) {
  await page.viewport(1280, 900)
  onTestFinished(
    installFakeApi({
      console: {
        workspaces: {
          current: {
            plugin: {
              install: { marketplace: { post: install } },
              list: { installations: { ids: { post: installedPlugins } } },
              marketplace: { pkg: { get: () => ({ manifest }) } },
              tasks: { get: () => ({ tasks: [] }) },
              permission: {
                fetch: {
                  get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
                },
              },
            },
          },
        },
      },
    }),
  )
  const { queryClient, wrapper: ConsoleProvider } = createConsoleQueryWrapper({
    systemFeatures: { deployment_edition: 'CLOUD' },
  })
  seedModelProviderQueries(queryClient)
  const permissions = createPluginInstallPermissionStore({ canInstallPlugin: true })
  const screen = await render(
    <ConsoleProvider>
      <PluginInstallPermissionContext value={permissions}>
        <RefreshableList cardRender={cardRender} refreshed={[pluginB]} />
      </PluginInstallPermissionContext>
    </ConsoleProvider>,
  )
  const card = (name: string) => screen.getByRole('button', { name, exact: true })
  return {
    screen,
    queryClient,
    card,
    openInstaller: async (name: string) => {
      await card(name).hover({ position: { x: 20, y: 20 } })
      await page
        .elementLocator(document.querySelector(`[data-marketplace-card="dify/${name}"]`)!)
        .getByRole('button', { name: 'plugin.detailPanel.operation.install', exact: true })
        .click()
      await expect.element(screen.getByRole('dialog', { name: installerTitle })).toBeVisible()
    },
  }
}

const refreshList = () => window.dispatchEvent(new Event('test:refresh-list'))

it('keeps the detail dialog of a plugin whose card leaves the list', async () => {
  const { screen, card } = await renderList()
  await card('plugin-a').click({ position: { x: 20, y: 20 } })
  const frame = screen.getByTitle(/^plugin-a/)
  await expect.element(frame).toBeInTheDocument()
  const frameElement = frame.element()

  refreshList()

  await expect
    .poll(() => document.querySelector('[data-marketplace-card="dify/plugin-a"]'))
    .toBeNull()
  await expect.element(screen.getByRole('dialog', { name: /plugin-a/ })).toBeVisible()
  expect(frame.element()).toBe(frameElement)

  await screen.getByRole('button', { name: 'common.operation.close' }).click()
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
})

it('keeps the installer of a plugin whose card leaves the list', async () => {
  const { screen, openInstaller } = await renderList()
  await openInstaller('plugin-a')

  refreshList()

  await expect
    .poll(() => document.querySelector('[data-marketplace-card="dify/plugin-a"]'))
    .toBeNull()
  await expect.element(screen.getByRole('dialog', { name: installerTitle })).toBeVisible()
})

it('keeps the installer of a provider card that leaves the list', async () => {
  const { screen } = await renderList({ cardRender: providerCard })
  const install = screen.getByRole('button', {
    name: 'plugin.detailPanel.operation.install plugin-a',
  })
  await screen.getByRole('article', { name: 'plugin-a' }).hover()
  await install.click()
  await expect.element(screen.getByRole('dialog', { name: installerTitle })).toBeVisible()

  refreshList()

  await expect.poll(() => install.query()).toBeNull()
  await expect.element(screen.getByRole('dialog', { name: installerTitle })).toBeVisible()
})

it('does not close the installer of the next plugin when an earlier installation answers', async () => {
  const response = createDeferred<typeof startedInstallation>()
  const { screen, queryClient, card, openInstaller } = await renderList({
    install: () => response.promise,
  })
  await openInstaller('plugin-a')
  await screen.getByRole('button', { name: 'plugin.installModal.install', exact: true }).click()
  await userEvent.keyboard('{Escape}')
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  await expect.element(card('plugin-b')).toBeVisible()
  await openInstaller('plugin-b')
  const installer = screen.getByRole('dialog', { name: installerTitle }).element()

  expect(queryClient.isMutating()).toBe(1)
  response.resolve(startedInstallation)
  await expect.poll(() => queryClient.isMutating()).toBe(0)

  expect(installer.isConnected).toBe(true)
  expect(installer.hasAttribute('data-open')).toBe(true)
})

it('folds a running installation into the task list when the user dismisses it', async () => {
  const taskTrigger = document.createElement('button')
  taskTrigger.id = 'plugin-task-trigger'
  document.body.append(taskTrigger)
  onTestFinished(() => taskTrigger.remove())
  const response = createDeferred<PluginInstallTaskStartResponse>()
  const { screen, queryClient, openInstaller } = await renderList({
    install: () => response.promise,
  })
  await openInstaller('plugin-a')
  const installer = screen.getByRole('dialog', { name: installerTitle }).element() as HTMLElement
  await screen.getByRole('button', { name: 'plugin.installModal.install', exact: true }).click()

  await userEvent.keyboard('{Escape}')

  await expect.poll(() => installer.style.transform).toContain('translate(')
  expect(installer.hasAttribute('data-open')).toBe(true)
  await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()

  response.resolve(startedInstallation)
  await expect.poll(() => queryClient.isMutating()).toBe(0)
})

it('starts over when the next plugin is opened while a finished installer closes', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { screen, openInstaller } = await renderList({
    install: async () => ({ all_installed: true, task_id: '' }),
  })
  await openInstaller('plugin-a')
  await screen.getByRole('button', { name: 'plugin.installModal.install', exact: true }).click()
  const finished = screen.getByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' })
  await expect.element(finished).toBeVisible()
  const popup = finished.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const openNext = vi.fn(() =>
    [...document.querySelectorAll<HTMLElement>('[data-marketplace-card="dify/plugin-b"] button')]
      .find((button) => button.textContent === 'plugin.detailPanel.operation.install')!
      .click(),
  )
  popup.addEventListener('transitionstart', (event) => {
    if (
      event.target === popup &&
      popup.hasAttribute('data-ending-style') &&
      !openNext.mock.calls.length
    )
      openNext()
  })

  await userEvent.keyboard('{Escape}')

  await expect.element(screen.getByRole('dialog', { name: installerTitle })).toBeVisible()
  await expect
    .element(screen.getByRole('button', { name: 'plugin.installModal.install', exact: true }))
    .toBeEnabled()
  expect(openNext).toHaveBeenCalledOnce()
})

it('plays the opening animation of every installer', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  const { screen, openInstaller } = await renderList()
  const animated = new Set<EventTarget | null>()
  const record = (event: Event) => animated.add(event.target)
  document.addEventListener('transitionrun', record)
  onTestFinished(() => document.removeEventListener('transitionrun', record))

  for (const name of ['plugin-a', 'plugin-b']) {
    await openInstaller(name)
    const installer = screen.getByRole('dialog', { name: installerTitle }).element()
    await expect.poll(() => animated.has(installer)).toBe(true)
    await userEvent.keyboard('{Escape}')
    await expect.element(screen.getByRole('dialog')).not.toBeInTheDocument()
  }
})

it('waits for the installed plugins before it loads the details of one', async () => {
  const response = createDeferred<{ plugins: ReturnType<typeof createPluginEntity>[] }>()
  const { screen, card } = await renderList({ installedPlugins: () => response.promise })
  await card('plugin-a').click({ position: { x: 20, y: 20 } })
  await expect.element(screen.getByRole('dialog', { name: /plugin-a/ })).toBeVisible()
  expect(
    screen
      .getByTitle(/^plugin-a/)
      .query()
      ?.getAttribute('src') ?? null,
  ).toBeNull()

  response.resolve({
    plugins: [
      createPluginEntity({
        id: 'installed-plugin-id',
        plugin_id: 'dify/plugin-a',
        plugin_unique_identifier: 'dify/plugin-a:1.0.0@test',
      }),
    ],
  })

  await expect
    .poll(
      () =>
        screen
          .getByTitle(/^plugin-a/)
          .query()
          ?.getAttribute('src') ?? '',
    )
    .toContain('installed=true')
})
