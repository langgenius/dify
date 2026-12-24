import type { ChildChunkResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { Sheet, SheetContent } from '@langgenius/dify-ui/sheet'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vite-plus/test'
import { toast } from '@/app/notifications'
import { AppToaster } from '@/app/notifications/app-toaster'
import { renderWithConsoleQuery as renderWithoutRouter } from '@/test/console/query-data'
import { createRouterTestRenderer, createTestNavigation } from '@/test/navigation'
import NewChildSegmentModal from '../new-child-segment'

const navigation = createTestNavigation({
  url: '/datasets/test-dataset-id/documents/test-document-id',
  params: { datasetId: 'test-dataset-id', documentId: 'test-document-id' },
})
const render = createRouterTestRenderer(renderWithoutRouter, navigation)

const toastErrorSpy = vi.spyOn(toast, 'error')
const toastSuccessSpy = vi.spyOn(toast, 'success')

// Mock document context
let mockParentMode = 'paragraph'
vi.mock('../../context', () => ({
  useDocumentContext: (selector: (state: { parentMode: string }) => unknown) => {
    return selector({ parentMode: mockParentMode })
  },
}))

// Mock segment list context
let mockFullScreen = false
const mockToggleFullScreen = vi.fn()
vi.mock('../segment-list-context', () => ({
  useSegmentListContext: (
    selector: (state: { fullScreen: boolean; toggleFullScreen: () => void }) => unknown,
  ) => {
    const state = {
      fullScreen: mockFullScreen,
      toggleFullScreen: mockToggleFullScreen,
    }
    return selector(state)
  },
}))

// Mock useAddChildSegment
const mockAddChildSegment = vi.fn()
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.childChunks.post': (
        input,
      ) => mockAddChildSegment(input),
    }),
  }
})

const child: ChildChunkResponse = {
  id: 'new-child-id',
  segment_id: 'chunk-1',
  position: 1,
  content: 'Valid content',
  word_count: 13,
  created_at: 1700000000,
  updated_at: 1700000000,
  type: 'customized',
}
const props = {
  chunkId: 'chunk-1',
  onCancel: vi.fn(),
  onSave: vi.fn(),
  viewNewlyAddedChildChunk: vi.fn(),
}
const save = () => screen.getByRole('button', { name: /common.operation.save/ })
beforeEach(() => {
  vi.clearAllMocks()
  toast.dismiss()
  mockFullScreen = false
  mockParentMode = 'paragraph'
  mockAddChildSegment.mockReset().mockResolvedValue({ data: child })
})
afterEach(() => toast.dismiss())

it('names the drawer after adding a child chunk', () => {
  render(
    <Sheet open>
      <SheetContent>
        <NewChildSegmentModal {...props} />
      </SheetContent>
    </Sheet>,
  )
  expect(
    screen.getByRole('dialog', { name: 'datasetDocuments.segment.addChildChunk' }),
  ).toBeInTheDocument()
})

it('rejects blank child content before sending the request', async () => {
  const user = userEvent.setup()
  render(
    <Sheet open>
      <SheetContent>
        <NewChildSegmentModal {...props} />
      </SheetContent>
    </Sheet>,
  )
  await user.type(screen.getByRole('textbox'), '  ')
  await user.click(save())
  expect(toastErrorSpy).toHaveBeenCalledWith('datasetDocuments.segment.contentEmpty')
  expect(mockAddChildSegment).not.toHaveBeenCalled()
})

async function saveChildContent(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByRole('textbox'), child.content)
  await user.click(save())
  await waitFor(() => expect(props.onSave).toHaveBeenCalledWith(child))
  expect(mockAddChildSegment).toHaveBeenCalledWith({
    params: {
      dataset_id: 'test-dataset-id',
      document_id: 'test-document-id',
      segment_id: 'chunk-1',
    },
    body: { content: child.content },
  })
  expect(toastSuccessSpy).toHaveBeenCalledOnce()
}

it('keeps the modal open and clears input after saving when add-another is checked', async () => {
  const user = userEvent.setup()
  render(
    <Sheet open>
      <SheetContent>
        <NewChildSegmentModal {...props} />
      </SheetContent>
    </Sheet>,
  )
  await saveChildContent(user)
  expect(screen.getByRole('textbox')).toHaveValue('')
  expect(props.onCancel).not.toHaveBeenCalled()
})

it('closes the modal after saving when add-another is unchecked', async () => {
  const user = userEvent.setup()
  render(
    <Sheet open>
      <SheetContent>
        <NewChildSegmentModal {...props} />
      </SheetContent>
    </Sheet>,
  )
  await user.click(screen.getByRole('checkbox', { name: 'datasetDocuments.segment.addAnother' }))
  await saveChildContent(user)
  expect(props.onCancel).toHaveBeenCalledOnce()
})

it('deduplicates full-doc child saves into one toast, opens the child from the action, and dismisses the toast', async () => {
  const user = userEvent.setup()
  mockParentMode = 'full-doc'
  mockFullScreen = true
  render(
    <>
      <AppToaster timeout={0} />
      <Sheet open>
        <SheetContent>
          <NewChildSegmentModal {...props} />
        </SheetContent>
      </Sheet>
    </>,
  )
  await user.type(screen.getByRole('textbox'), child.content)
  await user.click(save())
  await waitFor(() => expect(props.onSave).toHaveBeenCalledTimes(1))
  await user.type(screen.getByRole('textbox'), 'Second child content')
  await user.click(save())
  await waitFor(() => expect(props.onSave).toHaveBeenCalledTimes(2))
  expect(props.onSave).toHaveBeenLastCalledWith()
  expect(
    await screen.findAllByRole('dialog', { name: 'datasetDocuments.segment.childChunkAdded' }),
  ).toHaveLength(1)
  await user.click(screen.getByRole('button', { name: 'common.operation.view' }))
  expect(props.viewNewlyAddedChildChunk).toHaveBeenCalledOnce()
  await waitFor(() =>
    expect(
      screen.queryByRole('dialog', { name: 'datasetDocuments.segment.childChunkAdded' }),
    ).not.toBeInTheDocument(),
  )
  expect(screen.queryByRole('button', { name: 'common.operation.view' })).not.toBeInTheDocument()
})

it('omits the view toast action in full-doc mode when viewNewlyAddedChildChunk is not provided', async () => {
  const user = userEvent.setup()
  mockParentMode = 'full-doc'
  render(
    <>
      <AppToaster timeout={0} />
      <Sheet open>
        <SheetContent>
          <NewChildSegmentModal
            chunkId={props.chunkId}
            onCancel={props.onCancel}
            onSave={props.onSave}
          />
        </SheetContent>
      </Sheet>
    </>,
  )
  await user.type(screen.getByRole('textbox'), child.content)
  await user.click(save())
  expect(await screen.findByText('datasetDocuments.segment.childChunkAdded')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'common.operation.view' })).not.toBeInTheDocument()
})

it('cancels an edited draft without creating a child', async () => {
  const user = userEvent.setup()
  render(
    <Sheet open>
      <SheetContent>
        <NewChildSegmentModal {...props} />
      </SheetContent>
    </Sheet>,
  )
  await user.type(screen.getByRole('textbox'), 'Draft')
  await user.click(screen.getByRole('button', { name: /common.operation.cancel/ }))
  expect(props.onCancel).toHaveBeenCalledOnce()
  expect(mockAddChildSegment).not.toHaveBeenCalled()
})
