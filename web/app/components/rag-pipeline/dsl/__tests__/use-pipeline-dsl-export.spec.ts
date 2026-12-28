import { act } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { renderWorkflowCanvasHook } from '@/app/components/workflow/__tests__/workflow-test-env'
import { createHttpError } from '@/service/http-error'
import { createDeferred } from '@/test/deferred'
import { createRagPipelineSliceSlice } from '../../store'
import { usePipelineDslExport } from '../use-pipeline-dsl-export'

const toastMocks = vi.hoisted(() => ({
  call: vi.fn(),
  dismiss: vi.fn(),
  update: vi.fn(),
  promise: vi.fn(),
}))

// boundary: toast notifications are a global side-effect sink asserted directly by this hook contract.
vi.mock('@/app/notifications', () => ({
  toast: Object.assign(toastMocks.call, {
    success: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'success', message, ...options }),
    ),
    error: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'error', message, ...options }),
    ),
    warning: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'warning', message, ...options }),
    ),
    info: vi.fn((message: string, options?: Record<string, unknown>) =>
      toastMocks.call({ type: 'info', message, ...options }),
    ),
    dismiss: toastMocks.dismiss,
    update: toastMocks.update,
    promise: toastMocks.promise,
  }),
}))

const mockDoSyncWorkflowDraft = vi.fn()
const mockExportPipelineConfig = vi.fn()
const mockFetchWorkflowDraft = vi.fn()
// boundary: console transport for pipeline draft lookup and YAML export.
vi.mock('@/service/console', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/service/console')>()),
  consoleClient: {
    rag: {
      pipelines: {
        byPipelineId: {
          exports: { get: (...args: unknown[]) => mockExportPipelineConfig(...args) },
          workflows: {
            draft: { get: (...args: unknown[]) => mockFetchWorkflowDraft(...args) },
          },
        },
      },
    },
  },
}))

const mockDownloadBlob = vi.fn()
// boundary: browser download API is observed without triggering real file downloads.
vi.mock('@/utils/download', () => ({
  downloadBlob: (...args: unknown[]) => mockDownloadBlob(...args),
}))

const renderDSL = () =>
  renderWorkflowCanvasHook(() => usePipelineDslExport(mockDoSyncWorkflowDraft), {
    resource: { kind: 'knowledge-pipeline', pipelineId: 'test-pipeline-id' },
    injectWorkflowStoreSliceFn: createRagPipelineSliceSlice,
    initialStoreState: { knowledgeName: 'Test Knowledge Base' },
  })

describe('usePipelineDslExport', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockDoSyncWorkflowDraft.mockResolvedValue(undefined)
    mockExportPipelineConfig.mockResolvedValue({ data: 'yaml-content' })
    mockFetchWorkflowDraft.mockResolvedValue({ environment_variables: [] })
  })

  it('does not export a stale draft after synchronization reports a failure', async () => {
    mockDoSyncWorkflowDraft.mockImplementation(async (_options, callback) => {
      callback.onError()
      return null
    })
    const { result } = renderDSL()
    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
    })
    expect(mockExportPipelineConfig).not.toHaveBeenCalled()
    expect(mockDownloadBlob).not.toHaveBeenCalled()
    expect(toastMocks.call).toHaveBeenCalledTimes(1)
    expect(toastMocks.call).toHaveBeenCalledWith({ type: 'error', message: 'app.exportFailed' })
  })

  it('shows the translated error code when the draft sync before export fails', async () => {
    mockDoSyncWorkflowDraft.mockImplementation(async (_options, callback) => {
      callback.onError(
        createHttpError(
          { status: 400, statusText: '', headers: new Headers() },
          { code: 'invalid_input', message: 'Draft is invalid' },
        ),
      )
      return null
    })
    const { result } = renderDSL()
    await act(async () => {
      expect(await result.current.exportDSL()).toBe(false)
    })
    expect(toastMocks.call).toHaveBeenCalledExactlyOnceWith({
      type: 'error',
      message: 'requestErrors.code.invalid_input',
    })
  })

  it('allows export when draft synchronization is skipped for read-only access', async () => {
    mockDoSyncWorkflowDraft.mockResolvedValue(null)
    const { result } = renderDSL()
    await act(async () => {
      expect(await result.current.exportDSL()).toBe(true)
    })
    expect(mockDownloadBlob).toHaveBeenCalledTimes(1)
  })

  describe('exportDSL', () => {
    it.each([false, true])(
      'exports YAML with include secrets=%s and the pipeline filename',
      async (include) => {
        const { result } = renderDSL()

        await act(async () => {
          expect(await result.current.exportDSL(include)).toBe(true)
        })

        expect(mockExportPipelineConfig).toHaveBeenCalledExactlyOnceWith({
          params: { pipeline_id: 'test-pipeline-id' },
          query: { include_secret: String(include) },
        })
        expect(mockDownloadBlob).toHaveBeenCalledExactlyOnceWith({
          fileName: 'Test Knowledge Base.pipeline',
          data: expect.any(Blob),
        })
        const blob = mockDownloadBlob.mock.calls[0]![0].data as Blob
        expect(blob.type).toBe('application/yaml')
        expect(await blob.text()).toBe('yaml-content')
      },
    )

    it('handles export error', async () => {
      mockExportPipelineConfig.mockRejectedValue(new Error('Export failed'))

      const { result } = renderDSL()

      await act(async () => {
        expect(await result.current.exportDSL()).toBe(false)
      })

      expect(toastMocks.call).toHaveBeenCalledWith({
        type: 'error',
        message: 'app.exportFailed',
      })
    })

    it('shows the translated error code when the export request fails', async () => {
      mockExportPipelineConfig.mockRejectedValue(
        createHttpError(new Response(null, { status: 400 }), {
          code: 'invalid_input',
          message: 'Server says why',
        }),
      )
      const { result } = renderDSL()

      await act(async () => {
        expect(await result.current.exportDSL()).toBe(false)
      })

      expect(toastMocks.call).toHaveBeenCalledWith({
        type: 'error',
        message: 'requestErrors.code.invalid_input',
      })
    })

    it('ignores repeated exportDSL attempts while synchronization and download are in flight', async () => {
      const sync = createDeferred<void>()
      const deferred = createDeferred<{ data: string }>()
      mockDoSyncWorkflowDraft.mockReturnValue(sync.promise)
      mockExportPipelineConfig.mockReturnValue(deferred.promise)

      const { result } = renderDSL()
      let firstExport!: Promise<boolean>

      act(() => {
        firstExport = result.current.exportDSL()
      })
      expect(mockDoSyncWorkflowDraft).toHaveBeenCalledTimes(1)

      await act(async () => {
        expect(await result.current.exportDSL()).toBe(false)
        expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
      })
      expect(mockFetchWorkflowDraft).not.toHaveBeenCalled()

      await act(async () => {
        sync.resolve()
      })
      expect(mockExportPipelineConfig).toHaveBeenCalledTimes(1)

      await act(async () => {
        deferred.resolve({ data: 'yaml-content' })
        expect(await firstExport).toBe(true)
      })
    })
  })

  describe('exportDraft', () => {
    it('exports directly when no secret variables exist', async () => {
      mockFetchWorkflowDraft.mockResolvedValue({ environment_variables: [] })

      const { result } = renderDSL()

      await act(async () => {
        expect(await result.current.exportDraft()).toEqual({ status: 'exported' })
      })

      expect(mockFetchWorkflowDraft).toHaveBeenCalledWith({
        params: { pipeline_id: 'test-pipeline-id' },
      })
      expect(mockDoSyncWorkflowDraft).toHaveBeenCalled()
      expect(mockDownloadBlob).toHaveBeenCalledOnce()
    })

    it('returns confirmation-required when secret variables exist', async () => {
      const secretVars = [{ value_type: 'secret', name: 'API_KEY', value: 'masked' }]
      mockFetchWorkflowDraft.mockResolvedValue({
        environment_variables: [
          ...secretVars,
          { value_type: 'string', name: 'URL', value: 'https://example.com' },
        ],
      })

      const { result } = renderDSL()

      await act(async () => {
        expect(await result.current.exportDraft()).toEqual({
          status: 'confirmation-required',
          secretEnvList: secretVars,
        })
      })

      expect(mockDownloadBlob).not.toHaveBeenCalled()
      expect(mockExportPipelineConfig).not.toHaveBeenCalled()
    })

    it('handles export check error', async () => {
      mockFetchWorkflowDraft.mockRejectedValue(new Error('Fetch failed'))

      const { result } = renderDSL()

      await act(async () => {
        expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
      })

      expect(toastMocks.call).toHaveBeenCalledWith({
        type: 'error',
        message: 'app.exportFailed',
      })
    })

    it('shows the translated error code when the draft check fails', async () => {
      mockFetchWorkflowDraft.mockRejectedValue(
        createHttpError(new Response(null, { status: 403 }), {
          code: 'invalid_input',
          message: 'Server says why',
        }),
      )
      const { result } = renderDSL()

      await act(async () => {
        expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
      })

      expect(toastMocks.call).toHaveBeenCalledWith({
        type: 'error',
        message: 'requestErrors.code.invalid_input',
      })
    })

    it('ignores repeated exportDraft attempts while checking and cancels on unmount', async () => {
      const draftDeferred = createDeferred<{ environment_variables: unknown[] }>()
      mockFetchWorkflowDraft.mockReturnValue(draftDeferred.promise)

      const { result, unmount } = renderDSL()
      let firstCheck!: ReturnType<typeof result.current.exportDraft>

      act(() => {
        firstCheck = result.current.exportDraft()
      })

      await act(async () => {
        expect(await result.current.exportDraft()).toEqual({ status: 'failed' })
        expect(await result.current.exportDSL()).toBe(false)
      })
      expect(mockFetchWorkflowDraft).toHaveBeenCalledTimes(1)

      unmount()
      await act(async () => {
        draftDeferred.resolve({ environment_variables: [] })
        expect(await firstCheck).toEqual({ status: 'cancelled' })
      })
      expect(mockDoSyncWorkflowDraft).not.toHaveBeenCalled()
      expect(mockExportPipelineConfig).not.toHaveBeenCalled()
      expect(toastMocks.call).not.toHaveBeenCalled()
    })
  })
})
