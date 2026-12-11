import type { ReactNode } from 'react'
import type { EvaluationResourceType } from '../types'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { createDeferred } from '@/test/deferred'
import { useEvaluationLogsQuery, useEvaluationRunDetailQuery } from '../queries'

const mocks = vi.hoisted(() => ({
  datasetLogs: vi.fn(),
  targetLogs: vi.fn(),
  datasetRunDetail: vi.fn(),
  targetRunDetail: vi.fn(),
}))

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'datasets.byDatasetId.evaluation.logs.get': mocks.datasetLogs,
      'byEvaluateTargetType.byEvaluateTargetId.evaluation.logs.get': mocks.targetLogs,
      'datasets.byDatasetId.evaluation.runs.byRunId.get': mocks.datasetRunDetail,
      'byEvaluateTargetType.byEvaluateTargetId.evaluation.runs.byRunId.get': mocks.targetRunDetail,
    }),
  }
})

type LogsProps = { resourceType: EvaluationResourceType; resourceId: string; page: number }
type RunDetailProps = LogsProps & { runId: string | null }

const logs = (id: string) => ({ data: [{ id, status: 'completed' }], total: 40 })
const runDetail = (id: string, page: number) => ({
  run: { id, status: 'completed' },
  items: { data: [], page, total: 200 },
})

function createWrapper() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  )
}

const renderLogs = (initialProps: LogsProps) =>
  renderHook(
    ({ resourceType, resourceId, page }: LogsProps) =>
      useEvaluationLogsQuery({ resourceType, resourceId }, { page, pageSize: 20 }),
    { initialProps, wrapper: createWrapper() },
  )

const renderRunDetail = (initialProps: RunDetailProps) =>
  renderHook(
    ({ resourceType, resourceId, runId, page }: RunDetailProps) =>
      useEvaluationRunDetailQuery({ resourceType, resourceId }, { runId, page, pageSize: 100 }),
    { initialProps, wrapper: createWrapper() },
  )

describe('evaluation queries placeholder data', () => {
  beforeEach(() => {
    vi.resetAllMocks()
  })

  describe.each([
    { resourceType: 'datasets', handler: mocks.datasetLogs },
    { resourceType: 'apps', handler: mocks.targetLogs },
  ] as const)('useEvaluationLogsQuery for $resourceType', ({ resourceType, handler }) => {
    it('keeps the previous page while another page of the same resource loads', async () => {
      const nextPage = createDeferred<ReturnType<typeof logs>>()
      handler.mockImplementation(({ query }) =>
        query.page === 1 ? logs('run-page-1') : nextPage.promise,
      )
      const { result, rerender } = renderLogs({ resourceType, resourceId: 'resource-1', page: 1 })
      await waitFor(() => expect(result.current.isSuccess).toBe(true))

      rerender({ resourceType, resourceId: 'resource-1', page: 2 })

      await waitFor(() => expect(handler).toHaveBeenCalledTimes(2))
      expect(result.current.isPlaceholderData).toBe(true)
      expect(result.current.data).toEqual(logs('run-page-1'))

      nextPage.resolve(logs('run-page-2'))
      await waitFor(() => expect(result.current.data).toEqual(logs('run-page-2')))
      expect(result.current.isPlaceholderData).toBe(false)
    })

    it('drops the previous resource runs while another resource loads', async () => {
      handler.mockReturnValueOnce(logs('run-resource-1')).mockReturnValueOnce(new Promise(() => {}))
      const { result, rerender } = renderLogs({ resourceType, resourceId: 'resource-1', page: 1 })
      await waitFor(() => expect(result.current.isSuccess).toBe(true))

      rerender({ resourceType, resourceId: 'resource-2', page: 1 })

      await waitFor(() => expect(handler).toHaveBeenCalledTimes(2))
      expect(result.current.isPlaceholderData).toBe(false)
      expect(result.current.data).toBeUndefined()
    })
  })

  describe.each([
    { resourceType: 'datasets', handler: mocks.datasetRunDetail },
    { resourceType: 'apps', handler: mocks.targetRunDetail },
  ] as const)('useEvaluationRunDetailQuery for $resourceType', ({ resourceType, handler }) => {
    const props = { resourceType, resourceId: 'resource-1', runId: 'run-1', page: 1 }

    it('keeps the previous page while another page of the same run loads', async () => {
      const nextPage = createDeferred<ReturnType<typeof runDetail>>()
      handler.mockImplementation(({ query }) =>
        query.page === 1 ? runDetail('run-1', 1) : nextPage.promise,
      )
      const { result, rerender } = renderRunDetail(props)
      await waitFor(() => expect(result.current.isSuccess).toBe(true))

      rerender({ ...props, page: 2 })

      await waitFor(() => expect(handler).toHaveBeenCalledTimes(2))
      expect(result.current.isPlaceholderData).toBe(true)
      expect(result.current.data).toEqual(runDetail('run-1', 1))

      nextPage.resolve(runDetail('run-1', 2))
      await waitFor(() => expect(result.current.data).toEqual(runDetail('run-1', 2)))
      expect(result.current.isPlaceholderData).toBe(false)
    })

    it.each([
      { name: 'run', next: { ...props, runId: 'run-2' } },
      { name: 'resource', next: { ...props, resourceId: 'resource-2' } },
    ])('drops the previous run detail while another $name loads', async ({ next }) => {
      handler.mockReturnValueOnce(runDetail('run-1', 1)).mockReturnValueOnce(new Promise(() => {}))
      const { result, rerender } = renderRunDetail(props)
      await waitFor(() => expect(result.current.isSuccess).toBe(true))

      rerender(next)

      await waitFor(() => expect(handler).toHaveBeenCalledTimes(2))
      expect(result.current.isPlaceholderData).toBe(false)
      expect(result.current.data).toBeUndefined()
    })
  })
})
