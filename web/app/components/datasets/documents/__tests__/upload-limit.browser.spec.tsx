import { NuqsTestingAdapter } from 'nuqs/adapters/testing'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import DatasetDetailContext from '@/context/dataset-detail'
import { consoleQuery } from '@/service/console'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createTestNavigation } from '@/test/next-navigation'
import { DatasetACLPermission } from '@/utils/permission'
import Documents from '../index'

const preview = vi.hoisted(() => ({ enabled: false }))
// boundary: Exercise both downgrade and an exhausted quota independently of local preview defaults.
vi.mock(import('@/features/subscription-downgrade/preview-config'), async (importOriginal) => {
  const actual = await importOriginal()
  return {
    ...actual,
    subscriptionDowngradePreview: preview,
  }
})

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
  { scenario: 'downgrade preview', downgrade: true, size: 5 },
  { scenario: 'exhausted storage quota', downgrade: false, size: 50 },
])(
  'opens the upload limit from either Add file button under $scenario',
  async ({ downgrade, size }) => {
    preview.enabled = downgrade
    await page.viewport(1299, 772)
    const { wrapper: ConsoleProvider, queryClient } = createConsoleQueryWrapper({
      currentWorkspace: { role: 'owner' },
      systemFeatures: { deployment_edition: 'CLOUD' },
    })
    queryClient.setQueryData(consoleQuery.features.vectorSpace.get.queryKey(), {
      size,
      limit: 50,
      usage_unknown: false,
    })
    const { NavigationProvider, router } = createTestNavigation({
      url: `/datasets/${TEST_DATASET_ID}/documents`,
      params: { datasetId: TEST_DATASET_ID },
    })
    const screen = await render(
      <ConsoleProvider>
        <NuqsTestingAdapter>
          {/* oxlint-disable-next-line eslint-react/no-context-provider -- use-context-selector requires its Provider component. */}
          <DatasetDetailContext.Provider
            value={{
              dataset: createDatasetFixture({
                embedding_available: true,
                permission_keys: [DatasetACLPermission.Use],
              }),
            }}
          >
            <div className="isolate h-screen">
              <Documents datasetId={TEST_DATASET_ID} />
            </div>
          </DatasetDetailContext.Provider>
        </NuqsTestingAdapter>
      </ConsoleProvider>,
      { wrapper: NavigationProvider },
    )
    const addFile = screen.getByRole('button', { name: 'datasetDocuments.list.addFile' })
    await expect.element(addFile.nth(1)).toBeVisible()
    const dialog = screen.getByRole('dialog', { name: 'billing.vectorSpace.documentLimitTitle' })

    for (const entry of [addFile.nth(0), addFile.nth(1)]) {
      await expect.element(entry).toHaveAttribute('aria-haspopup', 'dialog')
      await entry.click()
      await expect.element(dialog).toBeVisible()
      await expect
        .element(dialog)
        .toHaveAccessibleDescription('billing.vectorSpace.documentLimitDescription')
      await expect
        .element(dialog.getByRole('button', { name: 'billing.upgradeBtn.plan' }))
        .toBeVisible()
      await dialog.getByRole('button', { name: 'common.operation.cancel' }).click()
      await expect.element(dialog).not.toBeInTheDocument()
      await expect.element(entry).toHaveFocus()
    }

    expect(router.push).not.toHaveBeenCalled()
  },
)
