import type { ConversationLogExportStatusResponse } from '@dify/contracts/api/console/apps/types.gen'
import { act } from '@testing-library/react'
import { renderHookWithConsoleQuery } from '@/test/console/query-data'
import { useLogExport } from '../use-log-export'

describe('useLogExport', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('stops polling ready exports whose email notification remains waiting', async () => {
    const statusRead = vi.fn(async (): Promise<ConversationLogExportStatusResponse> => ({
      task_id: 'task-1',
      status: 'ready',
      email_notification: 'waiting',
    }))

    const { result, unmount } = renderHookWithConsoleQuery(
      () =>
        useLogExport({
          enabled: true,
          latestOptions: {
            queryKey: ['log-export-test', 'latest'],
            queryFn: async () => ({ task: null }),
          },
          previewOptions: {
            queryKey: ['log-export-test', 'preview'],
            queryFn: async () => ({ counts: null }),
          },
          createOptions: (options) => ({
            ...options,
            mutationFn: async () => ({ task_id: 'task-1', status: 'pending' as const }),
          }),
          cancelOptions: (options) => ({
            ...options,
            mutationFn: async () => ({ task_id: 'task-1', status: 'canceled' as const }),
          }),
          emailOptions: (options) => ({
            ...options,
            mutationFn: async () => ({ email_notification: 'waiting' as const }),
          }),
          taskParams: (task_id) => ({ task_id }),
          statusOptions: (taskId) => ({
            queryKey: ['log-export-test', 'status', taskId],
            queryFn: statusRead,
          }),
        }),
      { systemFeatures: { is_email_setup: true } },
    )

    await act(async () => {
      result.current.create({})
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
