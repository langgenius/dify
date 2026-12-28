import type { DocumentStatusResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { ReactNode } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { createDeferred } from '@/test/deferred'
import {
  calculatePercent,
  isEmbeddingStatus,
  isTerminalStatus,
  useEmbeddingStatus,
  usePauseIndexing,
  useResumeIndexing,
} from '../use-embedding-status'

const { mockFetchIndexingStatus, mockPauseDocIndexing, mockResumeDocIndexing } = vi.hoisted(() => ({
  mockFetchIndexingStatus: vi.fn(),
  mockPauseDocIndexing: vi.fn(),
  mockResumeDocIndexing: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.documents.byDocumentId.indexingStatus.get': (input) =>
        mockFetchIndexingStatus(input),
      'datasets.byDatasetId.documents.byDocumentId.processing.pause.patch': (input) =>
        mockPauseDocIndexing(input),
      'datasets.byDatasetId.documents.byDocumentId.processing.resume.patch': (input) =>
        mockResumeDocIndexing(input),
    }),
  }
})

const createConsoleQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })

const createWrapper = () => {
  const queryClient = createConsoleQueryClient()
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}

const mockIndexingStatus = (
  overrides: Partial<DocumentStatusResponse> = {},
): DocumentStatusResponse => ({
  id: 'doc1',
  indexing_status: 'indexing',
  completed_segments: 50,
  total_segments: 100,
  processing_started_at: 0,
  parsing_completed_at: 0,
  cleaning_completed_at: 0,
  splitting_completed_at: 0,
  completed_at: null,
  paused_at: null,
  error: null,
  stopped_at: null,
  ...overrides,
})

describe('use-embedding-status', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it.each([
    ['indexing', true, false],
    ['splitting', true, false],
    ['parsing', true, false],
    ['cleaning', true, false],
    ['completed', false, true],
    ['paused', false, true],
    ['error', false, true],
    [undefined, false, false],
  ] as const)('classifies indexing status %s', (status, embedding, terminal) => {
    expect(isEmbeddingStatus(status)).toBe(embedding)
    expect(isTerminalStatus(status)).toBe(terminal)
  })

  describe('calculatePercent', () => {
    it('should calculate percent correctly', () => {
      expect(calculatePercent(50, 100)).toBe(50)
    })

    it('should return 0 when total is 0', () => {
      expect(calculatePercent(50, 0)).toBe(0)
    })

    it('should return 0 when total is undefined', () => {
      expect(calculatePercent(50, undefined)).toBe(0)
    })

    it('should return 0 when completed is undefined', () => {
      expect(calculatePercent(undefined, 100)).toBe(0)
    })

    it('should cap at 100 when percent exceeds 100', () => {
      expect(calculatePercent(150, 100)).toBe(100)
    })

    it('should round to nearest integer', () => {
      expect(calculatePercent(33, 100)).toBe(33)
      expect(calculatePercent(1, 3)).toBe(33)
    })
  })

  describe('useEmbeddingStatus', () => {
    it('should return initial state when disabled', () => {
      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1', enabled: false }),
        { wrapper: createWrapper() },
      )

      expect(mockFetchIndexingStatus).not.toHaveBeenCalled()
      expect(result.current.isEmbedding).toBe(false)
      expect(result.current.isCompleted).toBe(false)
      expect(result.current.isPaused).toBe(false)
      expect(result.current.isError).toBe(false)
      expect(result.current.percent).toBe(0)
    })

    it('should not fetch when datasetId is missing', () => {
      renderHook(() => useEmbeddingStatus({ documentId: 'doc1' }), { wrapper: createWrapper() })

      expect(mockFetchIndexingStatus).not.toHaveBeenCalled()
    })

    it('should not fetch when documentId is missing', () => {
      renderHook(() => useEmbeddingStatus({ datasetId: 'ds1' }), { wrapper: createWrapper() })

      expect(mockFetchIndexingStatus).not.toHaveBeenCalled()
    })

    it('should fetch indexing status when enabled with valid ids', async () => {
      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus())

      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1' }),
        { wrapper: createWrapper() },
      )

      await waitFor(() => {
        expect(result.current.isEmbedding).toBe(true)
      })

      expect(mockFetchIndexingStatus).toHaveBeenCalledWith({
        params: { dataset_id: 'ds1', document_id: 'doc1' },
      })
      expect(result.current.percent).toBe(50)
    })

    it('should set isCompleted when status is completed', async () => {
      mockFetchIndexingStatus.mockResolvedValue(
        mockIndexingStatus({
          indexing_status: 'completed',
          completed_segments: 100,
        }),
      )

      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1' }),
        { wrapper: createWrapper() },
      )

      await waitFor(() => {
        expect(result.current.isCompleted).toBe(true)
      })

      expect(result.current.percent).toBe(100)
    })

    it('should set isPaused when status is paused', async () => {
      mockFetchIndexingStatus.mockResolvedValue(
        mockIndexingStatus({
          indexing_status: 'paused',
        }),
      )

      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1' }),
        { wrapper: createWrapper() },
      )

      await waitFor(() => {
        expect(result.current.isPaused).toBe(true)
      })
    })

    it('should set isError when status is error', async () => {
      mockFetchIndexingStatus.mockResolvedValue(
        mockIndexingStatus({
          indexing_status: 'error',
          completed_segments: 25,
        }),
      )

      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1' }),
        { wrapper: createWrapper() },
      )

      await waitFor(() => {
        expect(result.current.isError).toBe(true)
      })
    })

    it('refreshes status after invalidation', async () => {
      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus())

      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1' }),
        { wrapper: createWrapper() },
      )

      await waitFor(() => {
        expect(result.current.isEmbedding).toBe(true)
      })

      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus({ indexing_status: 'paused' }))
      await act(async () => {
        result.current.invalidate()
      })
      await waitFor(() => expect(result.current.isPaused).toBe(true))
    })

    it('should provide resetStatus function that clears data and refetches status', async () => {
      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus())

      const { result } = renderHook(
        () => useEmbeddingStatus({ datasetId: 'ds1', documentId: 'doc1' }),
        { wrapper: createWrapper() },
      )

      await waitFor(() => {
        expect(result.current.data).toBeDefined()
      })

      const deferred = createDeferred<DocumentStatusResponse>()
      mockFetchIndexingStatus.mockReturnValueOnce(deferred.promise)

      // Reset status should clear the cached data and start a fresh fetch
      await act(async () => {
        result.current.resetStatus()
      })

      await waitFor(() => {
        expect(result.current.data).toBeUndefined()
      })
      await act(async () => {
        deferred.resolve(mockIndexingStatus({ indexing_status: 'paused' }))
      })
      await waitFor(() => {
        expect(result.current.isPaused).toBe(true)
      })
    })
  })

  describe('usePauseIndexing', () => {
    it('should call onSuccess callback on successful pause', async () => {
      mockPauseDocIndexing.mockResolvedValue({ result: 'success' })
      const onSuccess = vi.fn()

      const { result } = renderHook(
        () => usePauseIndexing({ datasetId: 'ds1', documentId: 'doc1', onSuccess }),
        { wrapper: createWrapper() },
      )

      await act(async () => {
        result.current.mutate()
      })

      await waitFor(() => {
        expect(onSuccess).toHaveBeenCalledOnce()
        expect(mockPauseDocIndexing).toHaveBeenCalledWith({
          params: { dataset_id: 'ds1', document_id: 'doc1' },
        })
      })
    })

    it('should call onError callback on failed pause', async () => {
      const error = new Error('Network error')
      mockPauseDocIndexing.mockRejectedValue(error)
      const onError = vi.fn()

      const { result } = renderHook(
        () => usePauseIndexing({ datasetId: 'ds1', documentId: 'doc1', onError }),
        { wrapper: createWrapper() },
      )

      await act(async () => {
        result.current.mutate()
      })

      await waitFor(() => {
        expect(onError).toHaveBeenCalled()
        expect(onError.mock.calls[0]![0]).toEqual(error)
      })
    })
  })

  describe('useResumeIndexing', () => {
    it('should call onSuccess callback on successful resume', async () => {
      mockResumeDocIndexing.mockResolvedValue({ result: 'success' })
      const onSuccess = vi.fn()

      const { result } = renderHook(
        () => useResumeIndexing({ datasetId: 'ds1', documentId: 'doc1', onSuccess }),
        { wrapper: createWrapper() },
      )

      await act(async () => {
        result.current.mutate()
      })

      await waitFor(() => {
        expect(onSuccess).toHaveBeenCalledOnce()
        expect(mockResumeDocIndexing).toHaveBeenCalledWith({
          params: { dataset_id: 'ds1', document_id: 'doc1' },
        })
      })
    })
  })
})
