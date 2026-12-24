import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { marketplaceLinks } from '@/features/marketplace/links'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { apiError, hold, setupFakeApi } from '@/test/fake-api'
import { createMarketplacePluginFixture } from '@/test/fixtures/plugin'
import InstallFromMarketplace from '../install-from-marketplace'

const model = createMarketplacePluginFixture({
  plugin_id: 'langgenius/openai',
  label: { 'en-US': 'OpenAI' },
})
const loading = () => screen.queryByRole('status', { name: 'common.loading' })

const fake = setupFakeApi(() => ({
  console: {
    workspaces: {
      current: {
        plugin: {
          permission: {
            fetch: {
              get: () => ({ install_permission: 'everyone', debug_permission: 'everyone' }),
            },
          },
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

const setup = () =>
  renderWithConsoleQuery(<InstallFromMarketplace marketplace={marketplaceLinks} searchText="" />)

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
