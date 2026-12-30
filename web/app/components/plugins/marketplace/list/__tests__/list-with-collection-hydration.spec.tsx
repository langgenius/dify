import type { MarketplaceCollection } from '@dify/contracts/marketplace'
import type { Plugin } from '@/app/components/plugins/types'
import { act, screen, waitFor } from '@testing-library/react'
import { hydrateRoot } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { createMarketplacePluginFixture } from '@/test/fixtures/plugin'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import ListWithCollection from '../list-with-collection'
import { PluginListDialogs } from '../plugin-list-dialogs'

const createPlugin = (name: string) =>
  createMarketplacePluginFixture({ plugin_id: name, name, label: { en_US: name } })

const createCollection = (name: string, label: string): MarketplaceCollection => ({
  name,
  label: { en_US: label },
  description: { en_US: `${label} plugins` },
  rule: name,
  created_at: '2026-06-01T00:00:00Z',
  updated_at: '2026-06-01T00:00:00Z',
  searchable: true,
  search_params: { query: name },
})

it('hydrates deferred collections without throwing when IntersectionObserver is unavailable', async () => {
  vi.stubGlobal('IntersectionObserver', undefined)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })

  const collections = [
    createCollection('featured', 'Featured'),
    createCollection('second', 'Second'),
  ]
  const pluginsMap: Record<string, Plugin[]> = {
    featured: [createPlugin('Plugin One')],
    second: [createPlugin('Hydrated fallback plugin')],
  }

  const createTree = () => {
    const { wrapper: ConsoleProvider } = createConsoleQueryWrapper({
      systemFeatures: { deployment_edition: 'CLOUD' },
    })
    const { wrapper: UrlState } = createNuqsTestWrapper({ hasMemory: true })
    return (
      <ConsoleProvider>
        <UrlState>
          <section id="marketplace-container" aria-label="Marketplace collections">
            <PluginListDialogs canInstall={false}>
              <ListWithCollection
                marketplaceCollections={collections}
                marketplaceCollectionPluginsMap={pluginsMap}
                deferOffscreenCollections
              />
            </PluginListDialogs>
          </section>
        </UrlState>
      </ConsoleProvider>
    )
  }

  const container = document.createElement('div')
  container.innerHTML = renderToString(createTree())
  document.body.append(container)

  const hydrationErrors: unknown[] = []
  let root: ReturnType<typeof hydrateRoot> | undefined
  onTestFinished(() => {
    act(() => {
      root?.unmount()
    })
    container.remove()
  })

  await act(async () => {
    root = hydrateRoot(container, createTree(), {
      onUncaughtError: (error) => hydrationErrors.push(error),
      onRecoverableError: (error) => hydrationErrors.push(error),
    })
  })

  await waitFor(() => {
    expect(screen.getByText('Hydrated fallback plugin')).toBeInTheDocument()
  })
  expect(hydrationErrors).toEqual([])
})
