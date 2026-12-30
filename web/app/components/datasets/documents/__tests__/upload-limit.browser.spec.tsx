import { createInstance } from 'i18next'
import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { I18nextProvider } from 'react-i18next'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import DatasetDetailContext from '@/context/dataset-detail'
import { ContextSelectorProvider } from '@/context/selector-provider'
import billing from '@/i18n/locales/en-US/billing.json'
import common from '@/i18n/locales/en-US/common.json'
import datasetDocuments from '@/i18n/locales/en-US/dataset-documents.json'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createTestNavigation } from '@/test/next-navigation'
import { DatasetACLPermission } from '@/utils/permission'
import Documents from '../index'

vi.unmock('react-i18next')

setupFakeApi({
  console: {
    datasets: {
      byDatasetId: {
        documents: {
          get: () => ({ data: [], page: 1, total: 0, limit: 10, has_more: false }),
        },
        metadata: { get: () => ({ doc_metadata: [], built_in_field_enabled: false }) },
      },
      metadata: { builtIn: { get: () => ({ fields: [] }) } },
    },
  },
})

it.each([
  {
    scenario: 'exhausted document quota',
    documentCount: 10,
    storageUsed: 5,
    title: 'Document limit reached',
    description: 'You’ve reached your plan’s document limit. Upgrade to add more documents.',
  },
  {
    scenario: 'exhausted storage quota',
    documentCount: 1,
    storageUsed: 62,
    title: 'Vector storage limit reached',
    description: 'You’ve used 62 MB of your 50 MB vector storage quota.',
  },
])(
  'opens the upload limit from either Add file button under $scenario',
  async ({ documentCount, storageUsed, title, description }) => {
    const i18n = createInstance()
    await i18n.init({
      lng: 'en-US',
      resources: { 'en-US': { billing, common, datasetDocuments } },
      keySeparator: false,
      interpolation: { escapeValue: false },
    })
    await page.viewport(1299, 772)
    const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
      currentWorkspace: { role: 'owner' },
      features: { documents_upload_quota: { size: documentCount, limit: 10 } },
      systemFeatures: { deployment_edition: 'CLOUD' },
    })
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
      size: storageUsed,
      limit: 50,
      usage_unknown: false,
    })
    const { NavigationProvider, router } = createTestNavigation({
      url: `/datasets/${TEST_DATASET_ID}/documents`,
      params: { datasetId: TEST_DATASET_ID },
    })
    const datasetContext = {
      dataset: createDatasetFixture({
        embedding_available: true,
        permission_keys: [DatasetACLPermission.Use],
      }),
    }
    const screen = await render(
      <I18nextProvider i18n={i18n}>
        <ConsoleProvider>
          <NuqsTestingAdapter>
            <ContextSelectorProvider context={DatasetDetailContext} value={datasetContext}>
              <div className="isolate h-screen">
                <Documents datasetId={TEST_DATASET_ID} />
              </div>
            </ContextSelectorProvider>
          </NuqsTestingAdapter>
        </ConsoleProvider>
      </I18nextProvider>,
      { wrapper: NavigationProvider },
    )
    const addFile = screen.getByRole('button', { name: 'Add file' })
    await expect.element(addFile.nth(1)).toBeVisible()
    const dialog = screen.getByRole('dialog', { name: title })

    for (const entry of [addFile.nth(0), addFile.nth(1)]) {
      await expect.element(entry).toHaveAttribute('aria-haspopup', 'dialog')
      await entry.click()
      await expect.element(dialog).toBeVisible()
      await expect.element(dialog).toHaveAccessibleDescription(description)
      await expect.element(dialog.getByRole('button', { name: 'Upgrade plan' })).toBeVisible()
      await dialog.getByRole('button', { name: 'Cancel' }).click()
      await expect.element(dialog).not.toBeInTheDocument()
      await expect.element(entry).toHaveFocus()
    }

    expect(router.push).not.toHaveBeenCalled()
  },
)
