import type {
  ConsoleSegmentListResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FileEntity } from '@/app/components/datasets/common/image-uploader/types'
import type { DocumentContextValue } from '@/app/components/datasets/documents/detail/context'
import type { ChunkingMode, ParentMode } from '@/models/datasets'
import type { SegmentImportStatus } from '@/types/dataset'
import { act, renderHook, waitFor } from '@testing-library/react'
import { ChunkingMode as ChunkingModeEnum } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import {
  createConsoleQueryClient,
  createConsoleQueryWrapper as createConsoleQueryWrapperWithoutRouter,
} from '@/test/console/query-data'
import { createDeferred } from '@/test/deferred'
import { createRouterTestWrapper, createTestNavigation } from '@/test/navigation'
import { segmentImportStatus } from '@/types/dataset'
import { useSegmentListData } from '../use-segment-list-data'

const navigation = createTestNavigation({ url: '/datasets/test/documents/test' })

const createConsoleQueryWrapper = (
  options?: Parameters<typeof createConsoleQueryWrapperWithoutRouter>[0],
) => ({
  wrapper: createRouterTestWrapper(
    createConsoleQueryWrapperWithoutRouter(options).wrapper,
    navigation,
  ),
})

// Mock file entity factory
const createMockFileEntity = (overrides: Partial<FileEntity> = {}): FileEntity => ({
  id: 'file-1',
  name: 'test.png',
  size: 1024,
  extension: 'png',
  mimeType: 'image/png',
  progress: 100,
  uploadedId: undefined,
  base64Url: undefined,
  ...overrides,
})

// Hoisted Mocks

const {
  mockDocForm,
  mockParentMode,
  mockDatasetId,
  mockDocumentId,
  mockNotify,
  mockEventEmitter,
  getSegments,
  mockSegmentListData,
  mockEnableSegment,
  mockDisableSegment,
  mockDeleteSegment,
  mockUpdateSegment,
} = vi.hoisted(() => {
  const mockParentMode: { current: ParentMode } = { current: 'paragraph' }
  const mockSegmentListData: { current: ConsoleSegmentListResponse | undefined } = {
    current: {
      data: [] as SegmentResponse[],
      total: 0,
      total_pages: 0,
      limit: 20,
      page: 1,
    },
  }
  return {
    mockDocForm: { current: 'text' as ChunkingMode },
    mockParentMode,
    mockDatasetId: { current: 'test-dataset-id' },
    mockDocumentId: { current: 'test-document-id' },
    mockNotify: vi.fn(),
    mockEventEmitter: { emit: vi.fn(), on: vi.fn(), off: vi.fn() },
    getSegments: vi.fn(),
    mockSegmentListData,
    mockEnableSegment: vi.fn(),
    mockDisableSegment: vi.fn(),
    mockDeleteSegment: vi.fn(),
    mockUpdateSegment: vi.fn(),
  }
})

vi.mock('../../../context', () => ({
  useDocumentContext: (selector: (value: DocumentContextValue) => unknown) => {
    const value: DocumentContextValue = {
      datasetId: mockDatasetId.current,
      documentId: mockDocumentId.current,
      docForm: mockDocForm.current,
      parentMode: mockParentMode.current,
    }
    return selector(value)
  },
}))

vi.mock('@/app/notifications', () => ({
  toast: {
    success: (message: string) => mockNotify({ type: 'success', message }),
    error: (message: string) => mockNotify({ type: 'error', message }),
  },
}))

vi.mock('@/context/event-emitter', () => ({
  useEventEmitterContextContext: () => ({ eventEmitter: mockEventEmitter }),
}))

const segmentListsKey = consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.key({
  input: { params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' } },
})

let queryClient = createConsoleQueryClient()
let mockQueryClient = {
  invalidateQueries: vi.spyOn(queryClient, 'invalidateQueries'),
  cancelQueries: vi.spyOn(queryClient, 'cancelQueries'),
}

const expectSegmentListsRefetched = () =>
  expect(mockQueryClient.invalidateQueries).toHaveBeenCalledWith({ queryKey: segmentListsKey })

const createWrapper = () => {
  queryClient.setQueryDefaults(segmentListsKey, { initialData: mockSegmentListData.current })
  return createConsoleQueryWrapper({ queryClient }).wrapper
}
const currentKey = consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryKey({
  input: {
    params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
    query: { page: 1, limit: 10, keyword: '', enabled: 'all' },
  },
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.documents.byDocumentId.segments.get': getSegments,
      'datasets.byDatasetId.documents.byDocumentId.segment.byAction.patch': (input: {
        params: { action: string }
      }) =>
        input.params.action === 'enable' ? mockEnableSegment(input) : mockDisableSegment(input),
      'datasets.byDatasetId.documents.byDocumentId.segments.delete': mockDeleteSegment,
      'datasets.byDatasetId.documents.byDocumentId.segments.bySegmentId.patch': mockUpdateSegment,
    }),
  }
})

const createMockSegment = (overrides: Partial<SegmentResponse> = {}): SegmentResponse => ({
  id: 'seg-1',
  position: 1,
  document_id: 'doc-1',
  content: 'Test content',
  sign_content: 'Test signed content',
  word_count: 100,
  tokens: 50,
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
  child_chunks: [],
  ...overrides,
})

const defaultOptions = {
  searchValue: '',
  selectedStatus: 'all' as boolean | 'all',
  selectedSegmentIds: [] as string[],
  importStatus: undefined as SegmentImportStatus | undefined,
  currentPage: 1,
  limit: 10,
  onCloseSegmentDetail: vi.fn(),
  clearSelection: vi.fn(),
}

// Tests

describe('useSegmentListData', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    queryClient = createConsoleQueryClient()
    mockQueryClient = {
      invalidateQueries: vi.spyOn(queryClient, 'invalidateQueries'),
      cancelQueries: vi.spyOn(queryClient, 'cancelQueries'),
    }
    getSegments.mockReset().mockImplementation(() => new Promise(() => {}))
    mockEnableSegment.mockReset().mockResolvedValue({ result: 'success' })
    mockDisableSegment.mockReset().mockResolvedValue({ result: 'success' })
    mockDeleteSegment.mockReset().mockResolvedValue({ result: 'success' })
    mockUpdateSegment.mockReset().mockResolvedValue({ data: createMockSegment() })
    mockDocForm.current = ChunkingModeEnum.text as ChunkingMode
    mockParentMode.current = 'paragraph'
    mockDatasetId.current = 'test-dataset-id'
    mockDocumentId.current = 'test-document-id'
    mockSegmentListData.current = {
      data: [],
      total: 0,
      total_pages: 0,
      limit: 20,
      page: 1,
    }
    navigation.navigate('/datasets/test/documents/test')
  })

  describe('totalText computation', () => {
    it('should show chunks count when not searching', () => {
      mockSegmentListData.current = {
        data: [],
        total: 10,
        total_pages: 1,
        limit: 20,
        page: 1,
      }

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      expect(result.current.totalText).toContain('10')
      expect(result.current.totalText).toContain('datasetDocuments.segment.chunks')
    })

    it('should show search results when searching', () => {
      mockSegmentListData.current = {
        data: [],
        total: 5,
        total_pages: 1,
        limit: 20,
        page: 1,
      }

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            searchValue: 'test',
          }),
        {
          wrapper: createWrapper(),
        },
      )

      expect(result.current.totalText).toContain('5')
      expect(result.current.totalText).toContain('datasetDocuments.segment.searchResults')
    })

    it('should show search results when status is filtered', () => {
      mockSegmentListData.current = {
        data: [],
        total: 3,
        total_pages: 1,
        limit: 20,
        page: 1,
      }

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            selectedStatus: true,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      expect(result.current.totalText).toContain('datasetDocuments.segment.searchResults')
    })

    it('should show parent chunks in parentChild paragraph mode', () => {
      mockDocForm.current = ChunkingModeEnum.parentChild
      mockParentMode.current = 'paragraph'
      mockSegmentListData.current = {
        data: [],
        total: 7,
        total_pages: 1,
        limit: 20,
        page: 1,
      }

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      expect(result.current.totalText).toContain('datasetDocuments.segment.parentChunks')
    })

    it('should show "--" when total is undefined', () => {
      mockSegmentListData.current = undefined

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      expect(result.current.totalText).toContain('--')
    })
  })

  describe('resetList', () => {
    it('should call clearSelection and invalidSegmentList', () => {
      const clearSelection = vi.fn()

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            clearSelection,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      act(() => {
        result.current.resetList()
      })

      expect(clearSelection).toHaveBeenCalled()
      expectSegmentListsRefetched()
    })
  })

  describe('after a toggle', () => {
    it('leaves a filtered segment list to the invalidation fallback', async () => {
      mockEnableSegment.mockResolvedValue({ result: 'success' })

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            selectedStatus: true,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      mockQueryClient.invalidateQueries.mockClear()
      await act(async () => {
        await result.current.onChangeSwitch(true, 'seg-1')
      })

      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalled()
    })
  })

  describe('onChangeSwitch', () => {
    it('should call enableSegment when enable is true', async () => {
      mockEnableSegment.mockResolvedValue({ result: 'success' })

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.onChangeSwitch(true, 'seg-1')
      })

      expect(mockEnableSegment).toHaveBeenCalledWith({
        params: {
          dataset_id: 'test-dataset-id',
          document_id: 'test-document-id',
          action: 'enable',
        },
        query: { segment_id: ['seg-1'] },
      })
      expect(mockNotify).not.toHaveBeenCalled()
    })

    it('should call disableSegment when enable is false', async () => {
      mockDisableSegment.mockResolvedValue({ result: 'success' })

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.onChangeSwitch(false, 'seg-1')
      })

      expect(mockDisableSegment).toHaveBeenCalledWith({
        params: {
          dataset_id: 'test-dataset-id',
          document_id: 'test-document-id',
          action: 'disable',
        },
        query: { segment_id: ['seg-1'] },
      })
    })

    it('should use selectedSegmentIds when segId is empty', async () => {
      mockEnableSegment.mockResolvedValue({ result: 'success' })

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            selectedSegmentIds: ['seg-1', 'seg-2'],
          }),
        {
          wrapper: createWrapper(),
        },
      )

      await act(async () => {
        await result.current.onChangeSwitch(true, '')
      })

      expect(mockEnableSegment).toHaveBeenCalledWith(
        expect.objectContaining({ query: { segment_id: ['seg-1', 'seg-2'] } }),
      )
      expect(mockNotify).toHaveBeenCalledWith({
        type: 'success',
        message: 'common.actionMsg.modifiedSuccessfully',
      })
    })

    it('should notify error on failure', async () => {
      mockEnableSegment.mockRejectedValue(new Error('Request failed'))

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await expect(result.current.onChangeSwitch(true, 'seg-1')).rejects.toThrow('Request failed')
      })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'Request failed',
      })
    })
  })

  describe('onDelete', () => {
    it('should call deleteSegment and leave list refresh to the invalidation fallback on success', async () => {
      const clearSelection = vi.fn()
      mockDeleteSegment.mockResolvedValue({ result: 'success' })

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            clearSelection,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      mockQueryClient.invalidateQueries.mockClear()
      await act(async () => {
        await result.current.onDelete('seg-1')
      })

      expect(mockDeleteSegment).toHaveBeenCalledWith({
        params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
        query: { segment_id: ['seg-1'] },
      })
      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalled()
      expect(mockNotify).toHaveBeenCalledWith({
        type: 'success',
        message: 'common.actionMsg.modifiedSuccessfully',
      })
    })

    it('should clear selection when deleting batch (no segId)', async () => {
      const clearSelection = vi.fn()
      mockDeleteSegment.mockResolvedValue({ result: 'success' })

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            selectedSegmentIds: ['seg-1', 'seg-2'],
            clearSelection,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      mockQueryClient.invalidateQueries.mockClear()
      await act(async () => {
        await result.current.onDelete('')
      })

      expect(mockDeleteSegment).toHaveBeenCalledWith({
        params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
        query: { segment_id: ['seg-1', 'seg-2'] },
      })
      expect(clearSelection).toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalled()
    })

    it('should notify error on failure', async () => {
      mockDeleteSegment.mockRejectedValue(new Error('Request failed'))

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await expect(result.current.onDelete('seg-1')).rejects.toThrow('Request failed')
      })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'Request failed',
      })
    })
  })

  describe('handleUpdateSegment', () => {
    it('should validate empty content', async () => {
      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.handleUpdateSegment('seg-1', '   ', '', [], [])
      })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'datasetDocuments.segment.contentEmpty',
      })
      expect(mockUpdateSegment).not.toHaveBeenCalled()
    })

    it('should validate empty question in QA mode', async () => {
      mockDocForm.current = ChunkingModeEnum.qa

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.handleUpdateSegment('seg-1', '', 'answer', [], [])
      })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'datasetDocuments.segment.questionEmpty',
      })
    })

    it('should validate empty answer in QA mode', async () => {
      mockDocForm.current = ChunkingModeEnum.qa

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.handleUpdateSegment('seg-1', 'question', '   ', [], [])
      })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'datasetDocuments.segment.answerEmpty',
      })
    })

    it('should validate attachments are uploaded', async () => {
      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.handleUpdateSegment(
          'seg-1',
          'content',
          '',
          [],
          [createMockFileEntity({ id: '1', name: 'test.png', uploadedId: undefined })],
        )
      })

      expect(mockNotify).toHaveBeenCalledWith({
        type: 'error',
        message: 'datasetDocuments.segment.allFilesUploaded',
      })
    })

    it('should call updateSegment with correct params', async () => {
      mockUpdateSegment.mockResolvedValue({ data: createMockSegment() })

      const onCloseSegmentDetail = vi.fn()
      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            onCloseSegmentDetail,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      await act(async () => {
        await result.current.handleUpdateSegment('seg-1', 'updated content', '', ['keyword1'], [])
      })

      expect(mockUpdateSegment).toHaveBeenCalledWith({
        params: {
          dataset_id: 'test-dataset-id',
          document_id: 'test-document-id',
          segment_id: 'seg-1',
        },
        body: {
          content: 'updated content',
          keywords: ['keyword1'],
          attachment_ids: [],
          summary: '',
        },
      })
      // The other status views refresh with the invalidation fallback.
      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalledWith({
        queryKey: segmentListsKey,
        refetchType: 'none',
      })
      expect(mockNotify).toHaveBeenCalledWith({
        type: 'success',
        message: 'common.actionMsg.modifiedSuccessfully',
      })
      expect(onCloseSegmentDetail).toHaveBeenCalled()
      expect(mockEventEmitter.emit).toHaveBeenCalledWith('update-segment')
      expect(mockEventEmitter.emit).toHaveBeenCalledWith('update-segment-success')
      expect(mockEventEmitter.emit).toHaveBeenCalledWith('update-segment-done')
    })

    it('should not close modal when needRegenerate is true', async () => {
      mockUpdateSegment.mockResolvedValue({ data: createMockSegment() })

      const onCloseSegmentDetail = vi.fn()
      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            onCloseSegmentDetail,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      await act(async () => {
        await result.current.handleUpdateSegment('seg-1', 'content', '', [], [], 'summary', true)
      })

      expect(onCloseSegmentDetail).not.toHaveBeenCalled()
      expect(mockUpdateSegment).toHaveBeenCalledWith(
        expect.objectContaining({
          body: {
            content: 'content',
            attachment_ids: [],
            summary: 'summary',
            regenerate_child_chunks: true,
          },
        }),
      )
    })

    it('should include attachments in params', async () => {
      mockUpdateSegment.mockResolvedValue({ data: createMockSegment() })

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.handleUpdateSegment(
          'seg-1',
          'content',
          '',
          [],
          [createMockFileEntity({ id: '1', name: 'test.png', uploadedId: 'uploaded-1' })],
        )
      })

      expect(mockUpdateSegment).toHaveBeenCalledWith(
        expect.objectContaining({
          body: expect.objectContaining({ attachment_ids: ['uploaded-1'] }),
        }),
      )
    })
  })

  describe('viewNewlyAddedChunk', () => {
    it('should set needScrollToBottom and not call resetList when adding new page', () => {
      mockSegmentListData.current = {
        data: [],
        total: 10,
        total_pages: 1,
        limit: 20,
        page: 1,
      }

      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            limit: 10,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      act(() => {
        result.current.viewNewlyAddedChunk()
      })

      expect(result.current.needScrollToBottom.current).toBe(true)
    })

    it('should call resetList when not adding new page', () => {
      mockSegmentListData.current = {
        data: [],
        total: 5,
        total_pages: 1,
        limit: 20,
        page: 1,
      }

      const clearSelection = vi.fn()
      const { result } = renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            clearSelection,
            limit: 10,
          }),
        {
          wrapper: createWrapper(),
        },
      )

      act(() => {
        result.current.viewNewlyAddedChunk()
      })

      // resetList should be called
      expect(clearSelection).toHaveBeenCalled()
    })
  })

  describe('Mount and revalidation', () => {
    it('fetches once on an uncached initial mount without cancelling or invalidating', async () => {
      const firstLoad = createDeferred<ConsoleSegmentListResponse>()
      getSegments.mockReturnValueOnce(firstLoad.promise)
      const { wrapper } = createConsoleQueryWrapper({ queryClient })
      const clearSelection = vi.fn()

      const { result } = renderHook(
        () => useSegmentListData({ ...defaultOptions, clearSelection }),
        { wrapper },
      )

      expect(getSegments).toHaveBeenCalledTimes(1)
      expect(mockQueryClient.cancelQueries).not.toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalled()
      expect(clearSelection).not.toHaveBeenCalled()

      await act(async () => {
        firstLoad.resolve({
          data: [createMockSegment({ id: 'seg-1' })],
          total: 1,
          total_pages: 1,
          page: 1,
          limit: 10,
        })
        await firstLoad.promise
      })

      await waitFor(() => expect(result.current.segments.map((s) => s.id)).toEqual(['seg-1']))
      expect(getSegments).toHaveBeenCalledTimes(1)
      expect(mockQueryClient.cancelQueries).not.toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalled()
    })

    it('does not cancel an uncached initial load when another page is already cached', async () => {
      const page2Key =
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryKey({
          input: {
            params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
            query: { page: 2, limit: 10, keyword: '', enabled: 'all' },
          },
        })
      queryClient.setQueryData(page2Key, {
        data: [createMockSegment({ id: 'seg-2' })],
        total: 2,
        total_pages: 2,
        page: 2,
        limit: 10,
      })
      const firstLoad = createDeferred<ConsoleSegmentListResponse>()
      getSegments.mockReturnValueOnce(firstLoad.promise)
      const { wrapper } = createConsoleQueryWrapper({ queryClient })

      const { result } = renderHook(() => useSegmentListData(defaultOptions), { wrapper })

      expect(getSegments).toHaveBeenCalledTimes(1)
      expect(mockQueryClient.cancelQueries).not.toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).toHaveBeenCalledTimes(1)
      expect(mockQueryClient.invalidateQueries).toHaveBeenCalledWith({
        queryKey: segmentListsKey,
        refetchType: 'none',
        predicate: expect.any(Function),
      })
      expect(queryClient.getQueryState(page2Key)?.isInvalidated).toBe(true)
      expect(queryClient.getQueryState(currentKey)?.isInvalidated).toBe(false)

      await act(async () => {
        firstLoad.resolve({
          data: [createMockSegment({ id: 'seg-1' })],
          total: 2,
          total_pages: 2,
          page: 1,
          limit: 10,
        })
        await firstLoad.promise
      })

      await waitFor(() => expect(result.current.segments.map((s) => s.id)).toEqual(['seg-1']))
      expect(getSegments).toHaveBeenCalledTimes(1)
      expect(mockQueryClient.cancelQueries).not.toHaveBeenCalled()
    })

    it('revalidates cached segments when reopening a document within staleTime', async () => {
      const preImportList: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1', content: 'Pre-import chunk' })],
        total: 1,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const postImportList: ConsoleSegmentListResponse = {
        data: [
          createMockSegment({ id: 'seg-1', content: 'Pre-import chunk' }),
          createMockSegment({ id: 'seg-2', content: 'Imported chunk' }),
        ],
        total: 2,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const revalidation = createDeferred<ConsoleSegmentListResponse>()
      getSegments.mockResolvedValueOnce(preImportList).mockReturnValueOnce(revalidation.promise)
      const { wrapper } = createConsoleQueryWrapper({ queryClient })

      const firstVisit = renderHook(() => useSegmentListData(defaultOptions), { wrapper })
      await waitFor(() => expect(firstVisit.result.current.segments).toHaveLength(1))
      expect(firstVisit.result.current.totalText).toContain('1')

      firstVisit.unmount()
      mockQueryClient.invalidateQueries.mockClear()
      mockQueryClient.cancelQueries.mockClear()

      const reopen = renderHook(() => useSegmentListData(defaultOptions), { wrapper })
      expect(reopen.result.current.isLoadingSegmentList).toBe(false)
      expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-1'])
      expect(getSegments).toHaveBeenCalledTimes(2)
      expect(mockQueryClient.cancelQueries).not.toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).toHaveBeenCalledTimes(1)
      expect(mockQueryClient.invalidateQueries).toHaveBeenCalledWith({
        queryKey: segmentListsKey,
        refetchType: 'none',
        predicate: expect.any(Function),
      })

      await act(async () => {
        revalidation.resolve(postImportList)
        await revalidation.promise
      })

      await waitFor(() =>
        expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-1', 'seg-2']),
      )
      expect(reopen.result.current.totalText).toContain('2')
    })

    it('invalidates cached pages and filters on reopen so switching to cached page 2 refetches', async () => {
      const page2Key =
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryKey({
          input: {
            params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
            query: { page: 2, limit: 10, keyword: '', enabled: 'all' },
          },
        })
      const enabledFilterKey =
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryKey({
          input: {
            params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
            query: { page: 1, limit: 10, keyword: '', enabled: 'true' },
          },
        })
      const preImportPage1: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' })],
        total: 2,
        total_pages: 2,
        page: 1,
        limit: 10,
      }
      const preImportPage2: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-2', position: 2 })],
        total: 2,
        total_pages: 2,
        page: 2,
        limit: 10,
      }
      const preImportFiltered: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1', enabled: true })],
        total: 1,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const postImportPage1: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' }), createMockSegment({ id: 'seg-2' })],
        total: 4,
        total_pages: 2,
        page: 1,
        limit: 10,
      }
      const postImportPage2: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-3' }), createMockSegment({ id: 'seg-4' })],
        total: 4,
        total_pages: 2,
        page: 2,
        limit: 10,
      }
      const postImportFiltered: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' }), createMockSegment({ id: 'seg-3' })],
        total: 2,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const revalidatedPage2 = createDeferred<ConsoleSegmentListResponse>()
      getSegments
        .mockResolvedValueOnce(preImportPage1)
        .mockResolvedValueOnce(preImportPage2)
        .mockResolvedValueOnce(preImportFiltered)
        .mockResolvedValueOnce(postImportPage1)
        .mockReturnValueOnce(revalidatedPage2.promise)
        .mockResolvedValueOnce(postImportFiltered)

      const { wrapper } = createConsoleQueryWrapper({ queryClient })
      type VisitProps = { currentPage: number; selectedStatus: boolean | 'all' }

      const firstVisit = renderHook(
        ({ currentPage, selectedStatus }: VisitProps) =>
          useSegmentListData({ ...defaultOptions, currentPage, selectedStatus }),
        {
          wrapper,
          initialProps: { currentPage: 1, selectedStatus: 'all' },
        },
      )
      await waitFor(() =>
        expect(firstVisit.result.current.segments.map((s) => s.id)).toEqual(['seg-1']),
      )

      firstVisit.rerender({ currentPage: 2, selectedStatus: 'all' })
      await waitFor(() =>
        expect(firstVisit.result.current.segments.map((s) => s.id)).toEqual(['seg-2']),
      )

      firstVisit.rerender({ currentPage: 1, selectedStatus: true })
      await waitFor(() => expect(firstVisit.result.current.totalText).toContain('1'))

      expect(getSegments).toHaveBeenCalledTimes(3)

      firstVisit.unmount()
      mockQueryClient.invalidateQueries.mockClear()
      mockQueryClient.cancelQueries.mockClear()

      const reopen = renderHook(
        ({ currentPage, selectedStatus }: VisitProps) =>
          useSegmentListData({ ...defaultOptions, currentPage, selectedStatus }),
        {
          wrapper,
          initialProps: { currentPage: 1, selectedStatus: 'all' },
        },
      )

      // Reopen refreshes page 1 and marks other cached variants stale without eager refetches.
      expect(getSegments).toHaveBeenCalledTimes(4)
      expect(mockQueryClient.cancelQueries).not.toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).toHaveBeenCalledWith({
        queryKey: segmentListsKey,
        refetchType: 'none',
        predicate: expect.any(Function),
      })
      expect(queryClient.getQueryState(page2Key)?.isInvalidated).toBe(true)
      expect(queryClient.getQueryState(enabledFilterKey)?.isInvalidated).toBe(true)

      await waitFor(() =>
        expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-1', 'seg-2']),
      )
      expect(reopen.result.current.totalText).toContain('4')
      expect(getSegments).toHaveBeenCalledTimes(4)

      // Switching to cached page 2 uses the same observer and refetches updated chunks and totals.
      reopen.rerender({ currentPage: 2, selectedStatus: 'all' })
      expect(reopen.result.current.isLoadingSegmentList).toBe(false)
      expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-2'])
      expect(getSegments).toHaveBeenCalledTimes(5)
      expect(getSegments).toHaveBeenLastCalledWith({
        params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
        query: { page: 2, limit: 10, keyword: '', enabled: 'all' },
      })

      await act(async () => {
        revalidatedPage2.resolve(postImportPage2)
        await revalidatedPage2.promise
      })

      await waitFor(() =>
        expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-3', 'seg-4']),
      )
      expect(reopen.result.current.segmentListData?.total).toBe(4)
      expect(reopen.result.current.totalText).toContain('4')

      // Switching back to page 1 in the same visit reuses the already revalidated cache.
      reopen.rerender({ currentPage: 1, selectedStatus: 'all' })
      expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-1', 'seg-2'])
      expect(getSegments).toHaveBeenCalledTimes(5)

      // Re-applying a cached filter also refetches because mount marked every document variant stale.
      reopen.rerender({ currentPage: 1, selectedStatus: true })
      expect(getSegments).toHaveBeenCalledTimes(6)
      await waitFor(() =>
        expect(reopen.result.current.segments.map((s) => s.id)).toEqual(['seg-1', 'seg-3']),
      )
      expect(reopen.result.current.totalText).toContain('2')
    })
  })

  describe('Effect: pathname change', () => {
    it('clears selection and reloads when navigating to another document', () => {
      const clearSelection = vi.fn()
      const { rerender } = renderHook(
        () => useSegmentListData({ ...defaultOptions, clearSelection }),
        { wrapper: createWrapper() },
      )
      clearSelection.mockClear()
      mockQueryClient.invalidateQueries.mockClear()
      act(() => navigation.navigate('/datasets/test/documents/another'))
      rerender()
      expect(clearSelection).toHaveBeenCalledTimes(1)
      expectSegmentListsRefetched()
    })
  })

  describe('Effect: import status', () => {
    it('reloads the list when an in-progress import completes', async () => {
      const preImportList: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' })],
        total: 1,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const postImportList: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' }), createMockSegment({ id: 'seg-2' })],
        total: 2,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      getSegments.mockResolvedValueOnce(preImportList).mockResolvedValueOnce(postImportList)
      const { wrapper } = createConsoleQueryWrapper({ queryClient })
      const clearSelection = vi.fn()
      const { result, rerender } = renderHook(
        ({ importStatus }: { importStatus: SegmentImportStatus | undefined }) =>
          useSegmentListData({ ...defaultOptions, clearSelection, importStatus }),
        {
          wrapper,
          initialProps: {
            importStatus: segmentImportStatus.processing as SegmentImportStatus | undefined,
          },
        },
      )
      await waitFor(() => expect(result.current.segments.map((s) => s.id)).toEqual(['seg-1']))
      clearSelection.mockClear()
      mockQueryClient.invalidateQueries.mockClear()

      rerender({ importStatus: segmentImportStatus.completed })

      expect(clearSelection).toHaveBeenCalledTimes(1)
      expectSegmentListsRefetched()
      await waitFor(() =>
        expect(result.current.segments.map((s) => s.id)).toEqual(['seg-1', 'seg-2']),
      )

      // Dismissing the completed state back to undefined does not trigger another refresh.
      clearSelection.mockClear()
      mockQueryClient.invalidateQueries.mockClear()
      rerender({ importStatus: undefined })
      expect(clearSelection).not.toHaveBeenCalled()
      expect(mockQueryClient.invalidateQueries).not.toHaveBeenCalled()
      expect(getSegments).toHaveBeenCalledTimes(2)
    })

    it('clears selection and invalidates when mounted already in completed import status', () => {
      const clearSelection = vi.fn()
      renderHook(
        () =>
          useSegmentListData({
            ...defaultOptions,
            clearSelection,
            importStatus: segmentImportStatus.completed,
          }),
        { wrapper: createWrapper() },
      )
      expect(clearSelection).toHaveBeenCalledTimes(1)
      expectSegmentListsRefetched()
    })

    it('refreshes the active page and invalidates other cached pages when importStatus becomes completed', async () => {
      const page2Key =
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryKey({
          input: {
            params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
            query: { page: 2, limit: 10, keyword: '', enabled: 'all' },
          },
        })
      const preImportPage1: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' })],
        total: 2,
        total_pages: 2,
        page: 1,
        limit: 10,
      }
      const preImportPage2: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-2' })],
        total: 2,
        total_pages: 2,
        page: 2,
        limit: 10,
      }
      const postImportPage1: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-1' }), createMockSegment({ id: 'seg-3' })],
        total: 4,
        total_pages: 2,
        page: 1,
        limit: 10,
      }
      const postImportPage2: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-2' }), createMockSegment({ id: 'seg-4' })],
        total: 4,
        total_pages: 2,
        page: 2,
        limit: 10,
      }
      queryClient.setQueryData(page2Key, preImportPage2)
      getSegments
        .mockResolvedValueOnce(preImportPage1)
        .mockResolvedValueOnce(postImportPage1)
        .mockResolvedValueOnce(postImportPage2)
      const { wrapper } = createConsoleQueryWrapper({ queryClient })
      const clearSelection = vi.fn()
      type Props = { currentPage: number; importStatus: SegmentImportStatus | undefined }

      const initialProps: Props = {
        currentPage: 1,
        importStatus: segmentImportStatus.processing,
      }

      const { result, rerender } = renderHook(
        ({ currentPage, importStatus }: Props) =>
          useSegmentListData({ ...defaultOptions, currentPage, clearSelection, importStatus }),
        {
          wrapper,
          initialProps,
        },
      )
      await waitFor(() => expect(result.current.segments.map((s) => s.id)).toEqual(['seg-1']))
      clearSelection.mockClear()
      mockQueryClient.invalidateQueries.mockClear()

      rerender({ currentPage: 1, importStatus: segmentImportStatus.completed })

      expect(clearSelection).toHaveBeenCalledTimes(1)
      expectSegmentListsRefetched()
      expect(queryClient.getQueryState(page2Key)?.isInvalidated).toBe(true)
      await waitFor(() =>
        expect(result.current.segments.map((s) => s.id)).toEqual(['seg-1', 'seg-3']),
      )

      rerender({ currentPage: 2, importStatus: segmentImportStatus.completed })
      await waitFor(() =>
        expect(result.current.segments.map((s) => s.id)).toEqual(['seg-2', 'seg-4']),
      )
      expect(result.current.totalText).toContain('4')
    })
  })

  describe('QA Mode validation', () => {
    it('should set content and answer for QA mode', async () => {
      mockDocForm.current = ChunkingModeEnum.qa as ChunkingMode

      mockUpdateSegment.mockResolvedValue({ data: createMockSegment() })

      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })

      await act(async () => {
        await result.current.handleUpdateSegment('seg-1', 'question', 'answer', [], [])
      })

      expect(mockUpdateSegment).toHaveBeenCalledWith(
        expect.objectContaining({
          body: expect.objectContaining({
            content: 'question',
            answer: 'answer',
          }),
        }),
      )
    })
  })

  describe('cache updates', () => {
    it('updates only selected cached segments', async () => {
      mockSegmentListData.current = {
        data: [
          createMockSegment({ id: 'seg-1', enabled: false }),
          createMockSegment({ id: 'seg-2', enabled: false }),
          createMockSegment({ id: 'seg-3', enabled: false }),
        ],
        total: 3,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const { result } = renderHook(
        () => useSegmentListData({ ...defaultOptions, selectedSegmentIds: ['seg-1', 'seg-2'] }),
        { wrapper: createWrapper() },
      )
      const otherKey =
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.segments.get.queryKey({
          input: {
            params: { dataset_id: 'test-dataset-id', document_id: 'test-document-id' },
            query: { page: 1, limit: 10, keyword: '', enabled: 'false' },
          },
        })
      queryClient.setQueryData(otherKey, mockSegmentListData.current)
      await act(async () => result.current.onChangeSwitch(true))
      expect(queryClient.getQueryData(currentKey)?.data.map((segment) => segment.enabled)).toEqual([
        true,
        true,
        false,
      ])
      // The other status views refresh with the invalidation fallback.
      expect(queryClient.getQueryState(otherKey)?.isInvalidated).toBe(false)
      await waitFor(() => expect(result.current.segments[0]?.enabled).toBe(true))
    })

    it('applies a single updater to the real cache and leaves sibling segments intact', async () => {
      mockSegmentListData.current = {
        data: [createMockSegment({ id: 'seg-1' }), createMockSegment({ id: 'seg-2' })],
        total: 2,
        total_pages: 1,
        page: 1,
        limit: 10,
      }
      const { result } = renderHook(() => useSegmentListData(defaultOptions), {
        wrapper: createWrapper(),
      })
      act(() =>
        result.current.updateSegmentInCache('seg-1', (segment) => ({ ...segment, enabled: false })),
      )
      expect(queryClient.getQueryData(currentKey)?.data.map((segment) => segment.enabled)).toEqual([
        false,
        true,
      ])
      await waitFor(() => expect(result.current.segments[0]?.enabled).toBe(false))
    })

    it('does not synthesize list data when a mutation completes before the first response', async () => {
      mockSegmentListData.current = undefined
      const { result } = renderHook(
        () => useSegmentListData({ ...defaultOptions, selectedSegmentIds: ['seg-1'] }),
        { wrapper: createWrapper() },
      )
      await act(async () => result.current.onChangeSwitch(true))
      expect(queryClient.getQueryData(currentKey)).toBeUndefined()
    })

    it('keeps previous segments as placeholder data while page 2 is pending for the same document, and resets across document changes', async () => {
      const page1Data: ConsoleSegmentListResponse = {
        data: [createMockSegment({ id: 'seg-p1', content: 'Page 1 segment' })],
        total: 20,
        total_pages: 2,
        page: 1,
        limit: 10,
      }
      const page2Deferred = createDeferred<ConsoleSegmentListResponse>()
      const otherDocDeferred = createDeferred<ConsoleSegmentListResponse>()

      getSegments.mockImplementation(
        async (input: { params: { document_id: string }; query: { page: number } }) => {
          if (input.params.document_id === 'doc-other') return otherDocDeferred.promise
          if (input.query.page === 2) return page2Deferred.promise
          return page1Data
        },
      )

      const freshWrapper = createConsoleQueryWrapper().wrapper
      const { result, rerender } = renderHook(
        ({ page }: { page: number }) =>
          useSegmentListData({ ...defaultOptions, currentPage: page }),
        { initialProps: { page: 1 }, wrapper: freshWrapper },
      )

      await waitFor(() => expect(result.current.segments[0]?.id).toBe('seg-p1'))

      rerender({ page: 2 })

      await waitFor(() => expect(result.current.isPlaceholderSegmentList).toBe(true))
      expect(result.current.isLoadingSegmentList).toBe(false)
      expect(result.current.segments[0]?.id).toBe('seg-p1')

      await act(async () => {
        page2Deferred.resolve({
          ...page1Data,
          page: 2,
          data: [createMockSegment({ id: 'seg-p2', content: 'Page 2 segment' })],
        })
      })

      await waitFor(() => expect(result.current.segments[0]?.id).toBe('seg-p2'))
      expect(result.current.isPlaceholderSegmentList).toBe(false)

      mockDocumentId.current = 'doc-other'
      rerender({ page: 1 })

      await waitFor(() => expect(result.current.isLoadingSegmentList).toBe(true))
      expect(result.current.segments).toEqual([])
    })
  })
})
