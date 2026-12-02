import type { LogExportStatusApi, LogExportTaskStatus } from '../types'
import { act } from '@testing-library/react'
import { renderHookWithConsoleQuery } from '@/test/console/query-data'
import { useLogExportProgress } from '../use-log-export'

describe('useLogExportProgress', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('stops polling ready exports whose email notification remains waiting', async () => {
    const statusRead = vi.fn(async (): Promise<LogExportTaskStatus> => ({
      task_id: 'task-1',
      status: 'ready',
      email_notification: 'waiting',
    }))

    const byTaskId = {
      get: {
        queryOptions: (options: Record<string, unknown>) => ({
          ...options,
          queryKey: ['log-export-test', 'status', 'task-1'],
          queryFn: statusRead,
        }),
      },
      put: {
        mutationOptions: (options: Record<string, unknown>) => ({
          ...options,
          mutationFn: async () => ({ email_notification: 'waiting' as const }),
        }),
      },
      cancel: {
        post: {
          mutationOptions: (options: Record<string, unknown>) => ({
            ...options,
            mutationFn: async () => ({ task_id: 'task-1', status: 'canceled' as const }),
          }),
        },
      },
    } as unknown as LogExportStatusApi<{ app_id: string }>

    const { unmount } = renderHookWithConsoleQuery(
      () =>
        useLogExportProgress({
          byTaskId,
          params: { app_id: 'app-1', task_id: 'task-1' },
          initialTask: { task_id: 'task-1', status: 'pending' },
        }),
      { systemFeatures: { is_email_setup: true } },
    )

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(statusRead).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(15_000)
    })

    // Initial fetch + bounded follow-up polls within the 10s grace window, then polling stops.
    const callsAfterGraceWindow = statusRead.mock.calls.length
    expect(callsAfterGraceWindow).toBeGreaterThan(1)
    expect(callsAfterGraceWindow).toBeLessThanOrEqual(8)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(20_000)
    })
    expect(statusRead).toHaveBeenCalledTimes(callsAfterGraceWindow)
    unmount()
  })
})
