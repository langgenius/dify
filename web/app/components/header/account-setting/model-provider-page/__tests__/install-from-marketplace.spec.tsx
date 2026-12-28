import type { ConsoleQueryTestOptions } from '@/test/console/query-data'
import { zGetWorkspacesCurrentPluginMarketplacePkgResponse } from '@dify/contracts/api/console/workspaces/zod.gen'
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { marketplaceLinks } from '@/features/marketplace/links'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createMarketplacePluginFixture, createPluginEntity } from '@/test/fixtures/plugin'
import InstallFromMarketplace from '../install-from-marketplace'

const model = createMarketplacePluginFixture({
  category: 'model',
  plugin_id: 'langgenius/openai',
  label: { 'en-US': 'OpenAI' },
})
const loading = () => screen.queryByRole('status', { name: 'common.loading' })

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          installedIds: { get: () => ({ plugin_ids: [] }) },
        },
      },
    },
  },
  marketplace: {
    collectionPlugins: () => ({ data: { plugins: [] } }),
    searchAdvanced: () => ({ data: { plugins: [model], total: 1 } }),
  },
}))

beforeEach(() => {
  vi.stubGlobal('IntersectionObserver', undefined)
})

const setup = (searchText = '', options: ConsoleQueryTestOptions = {}) =>
  renderWithConsoleQuery(
    <InstallFromMarketplace marketplace={marketplaceLinks} searchText={searchText} />,
    options,
  )

it('shows one loading state from the installed plugins to the catalog', async () => {
  const installed = hold(fake.console.workspaces.current.plugin.installedIds.get)
  setup()
  await installed.arrived
  expect(loading()).toBeInTheDocument()

  installed.resolve({ plugin_ids: [] })

  expect(await screen.findByRole('article', { name: 'OpenAI' })).toBeVisible()
  expect(loading()).not.toBeInTheDocument()
})

it('offers a retry instead of loading forever when the installed plugins fail', async () => {
  fake.console.workspaces.current.plugin.installedIds.get.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Unavailable' })
  })
  setup()
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')
  expect(loading()).not.toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: 'common.operation.retry' }))

  expect(await screen.findByRole('article', { name: 'OpenAI' })).toBeVisible()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('requests the catalog without waiting for the installed plugins, and leaves those out', async () => {
  const installed = hold(fake.console.workspaces.current.plugin.installedIds.get)
  const other = createMarketplacePluginFixture({
    plugin_id: 'langgenius/anthropic',
    label: { 'en-US': 'Anthropic' },
  })
  fake.marketplace.searchAdvanced.mockResolvedValueOnce({
    data: { plugins: [model, other], total: 2 },
  })
  setup()
  await installed.arrived
  await waitFor(() => expect(fake.marketplace.searchAdvanced).toHaveBeenCalledOnce())
  expect(loading()).toBeInTheDocument()

  installed.resolve({ plugin_ids: ['langgenius/openai'] })

  expect(await screen.findByRole('article', { name: 'Anthropic' })).toBeVisible()
  expect(screen.queryByRole('article', { name: 'OpenAI' })).not.toBeInTheDocument()
})

it('offers a retry instead of an empty list when the catalog fails', async () => {
  fake.marketplace.searchAdvanced.mockImplementationOnce(() => {
    throw apiError({ status: 503, message: 'Unavailable' })
  })
  setup()
  expect(await screen.findByRole('alert')).toHaveTextContent('common.errorBoundary.title')

  await userEvent.click(screen.getByRole('button', { name: 'common.operation.retry' }))

  expect(await screen.findByRole('article', { name: 'OpenAI' })).toBeVisible()
})

it('searches only once the installed plugins are known, and excludes them', async () => {
  const installed = hold(fake.console.workspaces.current.plugin.installedIds.get)
  setup('open')
  await installed.arrived
  await waitFor(() => expect(fake.marketplace.collectionPlugins).toHaveBeenCalled())
  expect(fake.marketplace.searchAdvanced).not.toHaveBeenCalled()

  installed.resolve({ plugin_ids: ['langgenius/tongyi'] })

  await waitFor(() => expect(fake.marketplace.searchAdvanced).toHaveBeenCalledOnce())
  expect(fake.marketplace.searchAdvanced.mock.calls[0]![0]).toMatchObject({
    body: { query: 'open', exclude: ['langgenius/tongyi'] },
  })
})

it('keeps reporting an installation when the search that follows it fails', async () => {
  let isInstalled = false
  fake.console.workspaces.current.plugin.installedIds.get.mockImplementation(() => ({
    plugin_ids: isInstalled ? [model.plugin_id] : [],
  }))
  fake.marketplace.searchAdvanced.mockImplementation(() => {
    if (isInstalled) throw apiError({ status: 503, message: 'Unavailable' })
    return { data: { plugins: [model], total: 1 } }
  })
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient)
  fake.use({
    console: {
      workspaces: {
        current: {
          modelProviders: { summary: { get: () => ({ data: [], plugins: {} }) } },
          models: { modelTypes: { byModelType: { get: () => ({ data: [] }) } } },
          plugin: {
            install: {
              marketplace: {
                post: () => {
                  isInstalled = true
                  return { all_installed: true, task_id: '' }
                },
              },
            },
            list: { installations: { ids: { post: () => ({ plugins: [] }) } } },
            tasks: { get: () => ({ tasks: [] }) },
            marketplace: {
              pkg: {
                get: () =>
                  zGetWorkspacesCurrentPluginMarketplacePkgResponse.parse({
                    manifest: createPluginEntity().declaration,
                  }),
              },
            },
          },
        },
      },
    },
  })
  setup('open', { queryClient, workspacePermissionKeys: ['plugin.install'] })
  await userEvent.click(
    await screen.findByRole('button', { name: 'plugin.detailPanel.operation.install OpenAI' }),
  )
  const installer = await screen.findByRole('dialog', { name: 'plugin.installModal.installPlugin' })
  await userEvent.click(
    within(installer).getByRole('button', { name: 'plugin.installModal.install' }),
  )

  expect(await screen.findByText('common.errorBoundary.title')).toBeInTheDocument()
  expect(
    screen.getByRole('dialog', { name: 'plugin.installModal.installedSuccessfully' }),
  ).toBeVisible()
})
