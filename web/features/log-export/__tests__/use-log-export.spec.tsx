import { renderHook, waitFor } from '@testing-library/react'
import { toast } from '@/app/notifications'
import { createNuqsTestWrapper } from '@/test/nuqs-testing'
import { useLogExportDownloadErrorNotice } from '../use-log-export'

describe('useLogExportDownloadErrorNotice', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it.each([
    ['expired', 'appLog.export.downloadExpired'],
    ['not_ready', 'appLog.export.downloadNotReady'],
    ['forbidden', 'appLog.export.downloadForbidden'],
    ['failed', 'appLog.export.downloadFailed'],
    ['unexpected', 'appLog.export.downloadFailed'],
  ] as const)(
    'shows a toast for %s and clears export_download_error via nuqs while preserving other query params',
    async (code, expectedKey) => {
      const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
      const { wrapper, onUrlUpdate } = createNuqsTestWrapper({
        searchParams: `?page=2&export_download_error=${code}`,
        hasMemory: true,
      })

      renderHook(() => useLogExportDownloadErrorNotice(), { wrapper })

      expect(errorToast).toHaveBeenCalledExactlyOnceWith(expectedKey)
      await waitFor(() => {
        expect(onUrlUpdate).toHaveBeenCalledWith(
          expect.objectContaining({
            queryString: '?page=2',
            options: expect.objectContaining({ history: 'replace' }),
          }),
        )
      })
    },
  )
})
