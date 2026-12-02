import type { LogExportStatusApi, LogExportTaskStatus } from '../types'
import { act, renderHook } from '@testing-library/react'
import { toast } from '@/app/notifications'
import { renderHookWithConsoleQuery } from '@/test/console/query-data'
import { useLogExportDownloadErrorNotice, useLogExportProgress } from '../use-log-export'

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

describe('useLogExportDownloadErrorNotice', () => {
  afterEach(() => {
    window.history.replaceState(null, '', '/')
    vi.restoreAllMocks()
  })

  it.each([
    ['expired', 'appLog.export.downloadExpired'],
    ['not_ready', 'appLog.export.downloadNotReady'],
    ['forbidden', 'appLog.export.downloadForbidden'],
    ['failed', 'appLog.export.downloadFailed'],
  ] as const)(
    'shows a toast for %s and strips export_download_error while keeping other query params',
    (code, expectedKey) => {
      const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
      window.history.replaceState(null, '', `/app/app-1/logs?page=2&export_download_error=${code}`)

      renderHook(() => useLogExportDownloadErrorNotice())

      expect(errorToast).toHaveBeenCalledExactlyOnceWith(expectedKey)
      expect(window.location.pathname).toBe('/app/app-1/logs')
      expect(window.location.search).toBe('?page=2')
    },
  )
})
