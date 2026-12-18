import type { SegmentResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { page } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { EventEmitterContextProvider } from '@/context/event-emitter-provider'
import { ContextSelectorProvider } from '@/context/selector-provider'
import { ChunkingMode } from '@/models/datasets'
import { emulateReducedMotion } from '@/test/browser-media-emulation'
import { TEST_DATASET_ID } from '@/test/console/ids'
import { createConsoleQueryWrapper } from '@/test/console/query-data'
import { setupFakeApi } from '@/test/fake-api'
import { createFileUploadConfigFixture } from '@/test/fixtures/file-upload-config'
import { DocumentContext } from '../../context'
import Completed from '../index'

const DOCUMENT_ID = '9f1e3b5d-6c3d-4e4f-8a5b-3c4d5e6f7081'

const segment: SegmentResponse = {
  id: 'seg-1',
  position: 1,
  document_id: DOCUMENT_ID,
  content: 'Chunk body',
  sign_content: '',
  word_count: 10,
  tokens: 5,
  keywords: [],
  index_node_id: 'index-1',
  index_node_hash: 'hash-1',
  hit_count: 0,
  enabled: true,
  disabled_at: 0,
  disabled_by: '',
  status: 'completed',
  created_by: 'user-1',
  created_at: 1700000000,
  indexing_at: 1700000100,
  completed_at: 1700000200,
  error: null,
  stopped_at: 0,
  answer: null,
  summary: null,
  updated_by: null,
  updated_at: 1700000000,
  attachments: [],
  child_chunks: [
    {
      id: 'child-1',
      segment_id: 'seg-1',
      position: 1,
      content: 'Child body',
      word_count: 10,
      created_at: 1700000000,
      updated_at: 1700000000,
      type: 'automatic',
    },
  ],
}

setupFakeApi({
  console: {
    datasets: {
      byDatasetId: {
        documents: {
          byDocumentId: {
            segments: {
              get: () => ({ data: [segment], total: 1, total_pages: 1, page: 1, limit: 10 }),
            },
          },
        },
      },
    },
    files: { upload: { get: () => createFileUploadConfigFixture() } },
  },
})

async function renderChunks(docForm: ChunkingMode) {
  vi.stubGlobal('BASE_UI_ANIMATIONS_DISABLED', false)
  onTestFinished(() => {
    vi.unstubAllGlobals()
  })
  await emulateReducedMotion(false)
  await page.viewport(1280, 800)
  const { wrapper: Wrapper } = createConsoleQueryWrapper()
  await render(
    <Wrapper>
      <ContextSelectorProvider
        context={DocumentContext}
        value={{
          datasetId: TEST_DATASET_ID,
          documentId: DOCUMENT_ID,
          docForm,
          parentMode: 'paragraph',
          canEdit: true,
        }}
      >
        <EventEmitterContextProvider>
          <div className="isolate">
            <Completed
              embeddingAvailable
              showNewSegmentModal={false}
              onNewSegmentModalChange={vi.fn()}
              importStatus={undefined}
            />
          </div>
        </EventEmitterContextProvider>
      </ContextSelectorProvider>
    </Wrapper>,
  )
}

async function recordExitFrames<T>(popup: Element, read: () => T) {
  await expect.poll(() => popup.getAnimations().length).toBe(0)
  const frames: T[] = []
  popup.addEventListener('transitionstart', (event) => {
    if (event.target !== popup || !popup.hasAttribute('data-ending-style')) return
    const sample = () => {
      if (!popup.isConnected) return
      frames.push(read())
      requestAnimationFrame(sample)
    }
    sample()
  })
  return frames
}

it('keeps a full-screen chunk drawer full width with its content throughout the exit transition and drops the card highlight as it closes', async () => {
  await renderChunks(ChunkingMode.text)
  const opener = page.getByRole('button', { name: /datasetDocuments.segment.chunkDetail/ })
  const index = opener.getByText('datasetDocuments.segment.chunk-01', { exact: true })
  const indexColor = () => getComputedStyle(index.element()).color
  await expect.element(index).toBeVisible()
  const restingColor = indexColor()
  await opener.click()
  const dialog = page.getByRole('dialog', { name: 'datasetDocuments.segment.editChunk' })
  await expect.element(dialog).toBeVisible()
  expect(indexColor()).not.toBe(restingColor)
  await dialog.getByRole('button', { name: 'common.operation.zoomIn' }).click()
  await expect
    .element(dialog.getByRole('button', { name: 'common.operation.zoomOut' }))
    .toBeVisible()
  const popup = dialog.element()
  const frames = await recordExitFrames(popup, () => ({
    width: getComputedStyle(popup).width,
    text: popup.textContent ?? '',
    indexColor: indexColor(),
  }))
  const openWidth = getComputedStyle(popup).width
  expect(openWidth).toBe(`${window.innerWidth}px`)

  await dialog.getByRole('button', { name: 'common.operation.close' }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  expect(frames.length).toBeGreaterThan(1)
  for (const frame of frames) {
    expect(frame).toEqual({
      width: openWidth,
      text: expect.stringContaining('Chunk body'),
      indexColor: restingColor,
    })
  }
  expect(indexColor()).toBe(restingColor)
})

it('drops the child chunk highlight as its drawer closes', async () => {
  await renderChunks(ChunkingMode.parentChild)
  await page.getByRole('button', { name: /datasetDocuments.segment.childChunks/ }).click()
  const slice = page.getByText('Child body', { exact: true }).first()
  const sliceBackground = () => getComputedStyle(slice.element()).backgroundColor
  await expect.element(slice).toBeVisible()
  const restingBackground = sliceBackground()
  await slice.click()
  const dialog = page.getByRole('dialog', { name: 'datasetDocuments.segment.editChildChunk' })
  await expect.element(dialog).toBeVisible()
  expect(sliceBackground()).not.toBe(restingBackground)
  const frames = await recordExitFrames(dialog.element(), sliceBackground)

  await dialog.getByRole('button', { name: /common.operation.cancel/ }).click()

  await expect.element(dialog).not.toBeInTheDocument()
  expect(frames.length).toBeGreaterThan(1)
  for (const frame of frames) expect(frame).toBe(restingBackground)
  expect(sliceBackground()).toBe(restingBackground)
})
