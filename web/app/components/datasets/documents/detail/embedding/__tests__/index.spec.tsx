import type {
  DocumentStatusResponse,
  ProcessRuleResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { ReactNode } from 'react'
import type { DocumentContextValue } from '../../context'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { createErrorToastCaches } from '@/app/query-error-toast'
import { IndexingType, ProcessMode } from '@/models/datasets'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { RETRIEVE_METHOD } from '@/types/app'
import { DocumentContext } from '../../context'
import EmbeddingDetail from '../index'

const { mockFetchIndexingStatus, mockPauseDocIndexing, mockResumeDocIndexing, mockToast } =
  vi.hoisted(() => {
    const mockToast = Object.assign(vi.fn(), {
      success: vi.fn(),
      error: vi.fn(),
      warning: vi.fn(),
      info: vi.fn(),
      dismiss: vi.fn(),
      update: vi.fn(),
      promise: vi.fn(),
    })
    return {
      mockFetchIndexingStatus: vi.fn(),
      mockPauseDocIndexing: vi.fn(),
      mockResumeDocIndexing: vi.fn(),
      mockToast,
    }
  })

const mockProcessRule = (overrides: Partial<ProcessRuleResponse> = {}): ProcessRuleResponse => ({
  mode: ProcessMode.general,
  rules: {
    segmentation: { separator: '\n', max_tokens: 500, chunk_overlap: 50 },
    pre_processing_rules: [{ id: 'remove_extra_spaces', enabled: true }],
    parent_mode: 'full-doc',
    subchunk_segmentation: { separator: '\n', max_tokens: 200, chunk_overlap: 20 },
  },
  limits: { indexing_max_segmentation_tokens_length: 4000 },
  ...overrides,
})
vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.processRule.get': () => mockProcessRule(),
      'datasets.byDatasetId.documents.byDocumentId.indexingStatus.get': (input) =>
        mockFetchIndexingStatus(input),
      'datasets.byDatasetId.documents.byDocumentId.processing.pause.patch': (input) =>
        mockPauseDocIndexing(input),
      'datasets.byDatasetId.documents.byDocumentId.processing.resume.patch': (input) =>
        mockResumeDocIndexing(input),
    }),
  }
})
vi.mock('@/app/notifications', () => ({
  toast: mockToast,
}))

const indexingActions = [
  {
    action: 'pause',
    initialStatus: 'indexing',
    nextStatus: 'paused',
    mockRequest: mockPauseDocIndexing,
  },
  {
    action: 'resume',
    initialStatus: 'paused',
    nextStatus: 'indexing',
    mockRequest: mockResumeDocIndexing,
  },
] as const

const createConsoleQueryClient = () => {
  const queryClient = new QueryClient({
    ...createErrorToastCaches(),
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  })

  return queryClient
}

const createWrapper = (
  contextValue: DocumentContextValue = { datasetId: 'ds1', documentId: 'doc1' },
) => {
  const queryClient = createConsoleQueryClient()
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>
      <DocumentContext value={contextValue}>{children}</DocumentContext>
    </QueryClientProvider>
  )
}

const mockIndexingStatus = (
  overrides: Partial<DocumentStatusResponse> = {},
): DocumentStatusResponse => ({
  id: 'doc1',
  indexing_status: 'indexing',
  completed_segments: 50,
  total_segments: 100,
  processing_started_at: 1700000000,
  parsing_completed_at: 0,
  cleaning_completed_at: 0,
  splitting_completed_at: 0,
  completed_at: null,
  paused_at: null,
  error: null,
  stopped_at: null,
  ...overrides,
})

describe('EmbeddingDetail', () => {
  const defaultProps = {
    detailUpdate: vi.fn(),
    indexingType: IndexingType.QUALIFIED,
    retrievalMethod: RETRIEVE_METHOD.semantic,
  }

  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe('Rendering', () => {
    it('should render with provided datasetId and documentId props', async () => {
      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus())

      render(<EmbeddingDetail {...defaultProps} datasetId="custom-ds" documentId="custom-doc" />, {
        wrapper: createWrapper({ datasetId: '', documentId: '' }),
      })

      await waitFor(() => {
        expect(mockFetchIndexingStatus).toHaveBeenCalledWith({
          params: { dataset_id: 'custom-ds', document_id: 'custom-doc' },
        })
      })
    })

    it('should fall back to context values when props are not provided', async () => {
      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus())

      render(<EmbeddingDetail {...defaultProps} />, { wrapper: createWrapper() })

      await waitFor(() => {
        expect(mockFetchIndexingStatus).toHaveBeenCalledWith({
          params: { dataset_id: 'ds1', document_id: 'doc1' },
        })
      })
    })
  })

  it.each([
    { indexing_status: 'indexing', isLoading: true },
    { indexing_status: 'paused', isLoading: false },
    { indexing_status: 'error', isLoading: false },
  ] as const)(
    'shows placeholders for the coming chunks only while they are on their way when $indexing_status',
    async ({ indexing_status, isLoading }) => {
      mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus({ indexing_status }))
      const { container } = render(<EmbeddingDetail {...defaultProps} />, {
        wrapper: createWrapper(),
      })

      await screen.findByText(/50\s*\/\s*100/)
      expect(container.querySelector('[data-dify-skeleton]') !== null).toBe(isLoading)
    },
  )

  describe('Pause/Resume Actions', () => {
    it.each(indexingActions)(
      'shows the updated status without a success toast after $action',
      async ({ action, initialStatus, nextStatus, mockRequest }) => {
        const user = userEvent.setup()
        const response = createDeferred<{ result: string }>()
        mockRequest.mockReturnValueOnce(response.promise)
        mockFetchIndexingStatus.mockResolvedValue(
          mockIndexingStatus({ indexing_status: initialStatus }),
        )

        render(<EmbeddingDetail {...defaultProps} />, { wrapper: createWrapper() })

        const button = await screen.findByRole('button', { name: new RegExp(action, 'i') })
        await user.click(button)
        await waitFor(() => expect(button).toBeDisabled())
        expect(mockRequest).toHaveBeenCalledWith({
          params: { dataset_id: 'ds1', document_id: 'doc1' },
        })

        mockFetchIndexingStatus.mockResolvedValue(
          mockIndexingStatus({ indexing_status: nextStatus }),
        )
        await act(async () => {
          response.resolve({ result: 'success' })
        })

        const status = nextStatus === 'indexing' ? 'processing' : nextStatus
        expect(
          await screen.findByText(`datasetDocuments.embedding.${status}`, {}, { timeout: 4000 }),
        ).toBeInTheDocument()
        expect(mockToast.success).not.toHaveBeenCalled()
      },
    )

    it.each(indexingActions)(
      'reports a failed $action once and keeps the previous status',
      async ({ action, initialStatus, mockRequest }) => {
        const user = userEvent.setup()
        const response = createDeferred<{ result: string }>()
        mockRequest.mockReturnValueOnce(response.promise)
        mockFetchIndexingStatus.mockResolvedValue(
          mockIndexingStatus({ indexing_status: initialStatus }),
        )

        render(<EmbeddingDetail {...defaultProps} />, { wrapper: createWrapper() })

        const button = await screen.findByRole('button', { name: new RegExp(action, 'i') })
        await user.click(button)
        await waitFor(() => expect(button).toBeDisabled())
        const message = `Cannot ${action} this document`
        await act(async () => {
          response.reject(
            createHttpError(
              { status: 400, statusText: '', headers: new Headers() },
              { code: 'invalid_param', message, status: 400 },
            ),
          )
        })

        await waitFor(() => expect(button).toBeEnabled())
        const status = initialStatus === 'indexing' ? 'processing' : initialStatus
        expect(screen.getByText(`datasetDocuments.embedding.${status}`)).toBeInTheDocument()
        expect(mockToast.error).toHaveBeenCalledExactlyOnceWith(message)
      },
    )
  })

  it('refreshes document details when indexing reaches completion', async () => {
    mockFetchIndexingStatus.mockResolvedValue(mockIndexingStatus())
    const detailUpdate = vi.fn()
    const queryClient = createConsoleQueryClient()
    render(
      <QueryClientProvider client={queryClient}>
        <EmbeddingDetail
          {...defaultProps}
          datasetId="ds1"
          documentId="doc1"
          detailUpdate={detailUpdate}
        />
      </QueryClientProvider>,
    )
    expect(await screen.findByText(/50\/100/)).toBeInTheDocument()
    expect(detailUpdate).not.toHaveBeenCalled()
    act(() =>
      queryClient.setQueryData(
        consoleQuery.datasets.byDatasetId.documents.byDocumentId.indexingStatus.get.queryKey({
          input: { params: { dataset_id: 'ds1', document_id: 'doc1' } },
        }),
        mockIndexingStatus({ indexing_status: 'completed' }),
      ),
    )
    await waitFor(() => expect(detailUpdate).toHaveBeenCalledOnce())
    expect(screen.getByText(/embedding\.completed/i)).toBeInTheDocument()
  })
})
