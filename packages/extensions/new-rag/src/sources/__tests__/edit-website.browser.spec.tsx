import type { SourceApi } from './source-server'
import { apiError } from '@dify/web-sdk/testing'
import { page } from 'vite-plus/test/browser'
import { SourcesPage } from '../page'
import { clearSourceClients, renderSources as render } from './source-browser-env'
import { firecrawlDatasourcePlugin, source, sourceConnectionResponse } from './source-fixtures'
import {
  connectionResponses,
  pluginResponses,
  resetSourceServer,
  serveWebsitePreview,
  sourceResponse,
  sourceResponses,
} from './source-server'

let fake: SourceApi
beforeEach(() => {
  fake = resetSourceServer()
})
afterEach(() => {
  clearSourceClients()
  vi.useRealTimers()
})

describe('Sources: edit-website', () => {
  it('shows a failed connection lookup inline and retries it', async () => {
    pluginResponses.data = [firecrawlDatasourcePlugin]
    sourceResponses.data = {
      pages: [
        {
          items: [
            source({
              connectionId: 'connection-1',
              metadata: {
                parameters: { url: 'https://docs.example.com/' },
                providerId: 'plugin-daemon-website',
                providerName: 'Firecrawl',
              },
              uri: 'https://docs.example.com/',
            }),
          ],
        },
      ],
    }
    connectionResponses.error = apiError({ status: 503, message: 'Connections unavailable' })
    connectionResponses.refresh.mockImplementation(() => {
      connectionResponses.error = null
      connectionResponses.data = { pages: [{ items: [sourceConnectionResponse] }] }
    })

    await render(<SourcesPage knowledgeSpaceId="space-1" />)
    await page
      .getByRole('button', {
        name: 'knowledgeSources.sourceActions:{"name":"Product documentation"}',
      })
      .click()
    await page.getByRole('menuitem', { name: 'common.operation.edit' }).click()

    // A message without a cataloged code gives way to the editor's own text.
    const failure = page.getByRole('alert').filter({ hasText: 'knowledgeSpace.providerLoadFailed' })
    await expect.element(failure).toBeVisible()
    await page.getByRole('button', { name: 'common.operation.retry' }).click()
    await expect.element(failure).not.toBeInTheDocument()
    expect(connectionResponses.refresh).toHaveBeenCalledOnce()
  })

  // spec: knowledge-sources/crawl-parameters-changed
  it('edits website source parameters from the row menu', async () => {
    pluginResponses.data = [firecrawlDatasourcePlugin]
    serveWebsitePreview([
      { source_url: 'https://handbook.example.com/getting-started', title: 'Getting started' },
    ])
    const websiteSource = source({
      connectionId: 'connection-1',
      metadata: {
        crawlOptions: { includeSubpages: true, limit: 100 },
        parameters: {
          url: 'https://docs.example.com/',
        },
        providerId: 'plugin-daemon-website',
        providerName: 'Firecrawl',
      },
      uri: 'https://docs.example.com/',
    })
    sourceResponses.data = { pages: [{ items: [websiteSource] }] }
    fake.console.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.patch.mockResolvedValue(
      sourceResponse(
        source({
          metadata: {
            ...websiteSource.metadata,
            crawlOptions: { includeSubpages: true, limit: 50 },
            parameters: {
              crawl_subpages: true,
              limit: 50,
              url: 'https://handbook.example.com/',
            },
          },
          uri: 'https://handbook.example.com/',
          version: 4,
        }),
      ),
    )

    await render(<SourcesPage knowledgeSpaceId="space-1" />)
    await page
      .getByRole('button', {
        name: 'knowledgeSources.sourceActions:{"name":"Product documentation"}',
      })
      .click()
    await page.getByRole('menuitem', { name: 'common.operation.edit' }).click()

    const rootUrl = page.getByRole('textbox', { name: 'Starting URL' })
    await expect.element(rootUrl).toHaveValue('https://docs.example.com/')
    await rootUrl.fill('https://handbook.example.com')
    await page.getByRole('button', { name: 'knowledgeSources.crawlOptions' }).click()
    await expect.element(page.getByRole('checkbox', { name: 'Follow links' })).toBeChecked()
    const maxPages = page.getByRole('spinbutton', {
      name: 'Page cap',
    })
    await expect.element(maxPages).toHaveValue(100)
    await maxPages.fill('50')
    await page.getByRole('button', { name: 'knowledgeSpace.preview' }).click()
    await page.getByRole('checkbox', { name: /Getting started/ }).click()
    await page.getByRole('button', { name: 'common.operation.save' }).click()

    await vi.waitFor(async () =>
      expect(
        fake.console.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.patch,
      ).toHaveBeenCalledWith({
        body: {
          expectedVersion: 3,
          name: 'Product documentation',
          providerParameters: {
            crawl_subpages: true,
            limit: 50,
            url: 'https://handbook.example.com',
          },
          selection: {
            kind: 'website_crawl',
            sourceUrls: ['https://handbook.example.com/getting-started'],
          },
          syncPolicy: { enabled: false, mode: 'manual' },
          uri: 'https://handbook.example.com/',
        },
        params: { control_space_id: 'space-1', source_id: 'source-1' },
      }),
    )
  })

  // spec: knowledge-sources/crawl-parameters-changed
  // spec: knowledge-sources/name-or-sync-policy-only
  it('requires a new selection only after changing crawl parameters or requesting a preview', async () => {
    pluginResponses.data = [firecrawlDatasourcePlugin]
    serveWebsitePreview()
    sourceResponses.data = {
      pages: [
        {
          items: [
            source({
              connectionId: 'connection-1',
              metadata: {
                datasourceParameterMode: 'exact',
                parameters: { url: 'https://docs.example.com/' },
                providerName: 'Firecrawl',
              },
            }),
          ],
        },
      ],
    }

    await render(<SourcesPage knowledgeSpaceId="space-1" />)
    await page
      .getByRole('button', {
        name: 'knowledgeSources.sourceActions:{"name":"Product documentation"}',
      })
      .click()
    await page.getByRole('menuitem', { name: 'common.operation.edit' }).click()
    await page.getByRole('button', { name: 'knowledgeSources.crawlOptions' }).click()

    const followLinks = page.getByRole('checkbox', { name: 'Follow links' })
    const saveButton = page.getByRole('button', { name: 'common.operation.save' })
    await expect.element(followLinks).toBeChecked()
    await expect.element(saveButton).toBeEnabled()

    await followLinks.click()
    await expect.element(saveButton).toBeDisabled()
    await followLinks.click()
    await expect.element(saveButton).toBeEnabled()

    await page.getByRole('button', { name: 'knowledgeSpace.preview' }).click()
    await expect.element(saveButton).toBeDisabled()
    await page.getByRole('checkbox', { name: /Guide/ }).click()
    await expect.element(saveButton).toBeEnabled()
    await followLinks.click()
    await expect.element(saveButton).toBeDisabled()
  })

  it('removes a cleared optional website provider parameter', async () => {
    pluginResponses.data = [firecrawlDatasourcePlugin]
    serveWebsitePreview()
    const websiteSource = source({
      connectionId: 'connection-1',
      metadata: {
        datasourceParameterMode: 'exact',
        parameters: {
          include_paths: '/private/**',
          url: 'https://docs.example.com/',
        },
        providerName: 'Firecrawl',
      },
      uri: 'https://docs.example.com/',
    })
    sourceResponses.data = { pages: [{ items: [websiteSource] }] }
    fake.console.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.patch.mockResolvedValue(
      sourceResponse(
        source({
          metadata: {
            ...websiteSource.metadata,
            parameters: {
              crawl_subpages: true,
              limit: 100,
              url: 'https://docs.example.com/',
            },
          },
          version: 4,
        }),
      ),
    )

    await render(<SourcesPage knowledgeSpaceId="space-1" />)
    await page
      .getByRole('button', {
        name: 'knowledgeSources.sourceActions:{"name":"Product documentation"}',
      })
      .click()
    await page.getByRole('menuitem', { name: 'common.operation.edit' }).click()
    await page.getByRole('button', { name: 'knowledgeSources.crawlOptions' }).click()
    const includedPaths = page.getByRole('textbox', { name: 'Included paths' })
    await expect.element(includedPaths).toHaveValue('/private/**')
    await includedPaths.fill('')
    await page.getByRole('button', { name: 'knowledgeSpace.preview' }).click()
    await page.getByRole('checkbox', { name: /Guide/ }).click()
    await page.getByRole('button', { name: 'common.operation.save' }).click()

    await vi.waitFor(async () =>
      expect(
        fake.console.knowledgeFs.spaces.byControlSpaceId.sources.bySourceId.patch,
      ).toHaveBeenCalledWith({
        body: {
          expectedVersion: 3,
          name: 'Product documentation',
          providerParameters: {
            crawl_subpages: true,
            limit: 100,
            url: 'https://docs.example.com/',
          },
          selection: {
            kind: 'website_crawl',
            sourceUrls: ['https://docs.example.com/guide'],
          },
          syncPolicy: { enabled: false, mode: 'manual' },
          uri: 'https://docs.example.com/',
        },
        params: { control_space_id: 'space-1', source_id: 'source-1' },
      }),
    )
  })
})
