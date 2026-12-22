import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import DatasetDetailContext from '@/context/dataset-detail'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { seedModelProviderQueries } from '@/test/console/model-provider'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createDatasetFixture } from '@/test/fixtures/dataset'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { createTestNavigation } from '@/test/next-navigation'
import { RETRIEVE_METHOD } from '@/types/app'
import HitTestingPage from '../index'

setupFakeApi({
  console: {
    datasets: {
      byDatasetId: {
        queries: { get: () => ({ data: [], page: 1, limit: 10, total: 0, has_more: false }) },
      },
      retrievalSetting: {
        get: () => ({
          retrieval_method: [
            RETRIEVE_METHOD.semantic,
            RETRIEVE_METHOD.fullText,
            RETRIEVE_METHOD.hybrid,
          ],
        }),
      },
    },
    files: { upload: { get: () => createFileUploadConfigFixture() } },
  },
})

it('keeps the retrieval settings on screen throughout the exit transition', async () => {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  await page.viewport(1280, 800)
  const { queryClient, wrapper: Wrapper } = createConsoleQueryWrapper({
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: [],
  })
  seedModelProviderQueries(queryClient)
  const dataset = createDatasetFixture({
    id: TEST_DATASET_ID,
    indexing_technique: 'high_quality',
    retrieval_model_dict: {
      search_method: RETRIEVE_METHOD.semantic,
      reranking_enable: false,
      reranking_model: { reranking_provider_name: '', reranking_model_name: '' },
      top_k: 10,
      score_threshold_enabled: false,
      score_threshold: 0.5,
    },
    permission_keys: ['dataset.acl.retrieval_recall'],
  })
  const { NavigationProvider } = createTestNavigation({
    url: `/datasets/${TEST_DATASET_ID}/hit-testing`,
    params: { datasetId: TEST_DATASET_ID },
  })
  await render(
    <NavigationProvider>
      <Wrapper>
        <ContextSelectorProvider context={DatasetDetailContext} value={{ dataset }}>
          <div className="isolate h-screen">
            <HitTestingPage datasetId={TEST_DATASET_ID} />
          </div>
        </ContextSelectorProvider>
      </Wrapper>
    </NavigationProvider>,
  )
  await page.getByText(/semantic_search/).click()
  const dialog = page.getByRole('dialog', { name: 'datasetSettings.form.retrievalSetting.title' })
  await expect.element(dialog).toBeVisible()
  const popup = dialog.element()
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const exitFrames: string[] = []
  popup.addEventListener('transitionstart', (event) => {
    if (event.target !== popup || !popup.hasAttribute('data-ending-style')) return
    const sample = () => {
      if (!popup.isConnected) return
      exitFrames.push(popup.textContent ?? '')
      requestAnimationFrame(sample)
    }
    sample()
  })

  await dialog.getByRole('button', { name: 'common.operation.close' }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  expect(exitFrames.length).toBeGreaterThan(1)
  for (const frame of exitFrames)
    expect(frame).toContain('datasetSettings.form.retrievalSetting.title')
})
