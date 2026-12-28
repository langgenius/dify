import { toast } from '@dify/web-sdk/notifications'
import { apiError, setupFakeApi } from '@dify/web-sdk/testing'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement } from 'react'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import {
  logExportDownloadErrorCode,
  logExportLogsPagePath,
  resolveLogExportDownloadUrl,
  triggerLogExportFileDownload,
  useLogExportDownload,
} from '../download'

describe('resolveLogExportDownloadUrl', () => {
  it('passes through absolute HTTP(S) pre-signed storage URLs unchanged', () => {
    const signed = 'https://bucket.s3.amazonaws.com/exports/1.csv?X-Amz-Signature=abc'
    expect(resolveLogExportDownloadUrl(signed, '/console/api')).toBe(signed)
    expect(resolveLogExportDownloadUrl(signed, 'http://localhost:5001/console/api')).toBe(signed)
  })

  it.each([
    [
      '/console/api',
      '/files/log-exports/workflow/task-1?sign=abc',
      '/files/log-exports/workflow/task-1?sign=abc',
    ],
    [
      '/dify/console/api',
      '/files/log-exports/workflow/task-1?sign=abc',
      '/dify/files/log-exports/workflow/task-1?sign=abc',
    ],
    [
      'https://api.example.test/console/api',
      '/files/log-exports/agent/task-1?sign=abc',
      'https://api.example.test/files/log-exports/agent/task-1?sign=abc',
    ],
    [
      'http://localhost:5001/console/api/',
      '/files/log-exports/conversation/task-1?sign=abc',
      'http://localhost:5001/files/log-exports/conversation/task-1?sign=abc',
    ],
  ])('resolves relative /files/ URL against API_PREFIX %s', (apiPrefix, path, expected) => {
    expect(resolveLogExportDownloadUrl(path, apiPrefix)).toBe(expected)
  })

  it.each([
    'javascript:alert(1)',
    'data:text/csv,a,b',
    '/console/api/apps/1/file',
    '//evil.example/files/log-exports/workflow/1',
  ])('rejects unsupported download URL %s', (value) => {
    expect(() => resolveLogExportDownloadUrl(value, '/console/api')).toThrow()
  })
})

describe('logExportDownloadErrorCode', () => {
  it.each([
    [404, 'expired'],
    [409, 'not_ready'],
    [403, 'forbidden'],
    [500, 'failed'],
    [503, 'failed'],
  ] as const)('maps HTTP %i to %s', (status, expected) => {
    expect(logExportDownloadErrorCode(apiError({ status, message: 'err' }))).toBe(expected)
  })

  it('maps non-HTTP errors to failed', () => {
    expect(logExportDownloadErrorCode(new TypeError('Failed to fetch'))).toBe('failed')
  })
})

describe('logExportLogsPagePath', () => {
  it('builds app and agent logs paths', () => {
    expect(logExportLogsPagePath('conversation', 'app-1')).toBe('/app/app-1/logs')
    expect(logExportLogsPagePath('workflow', 'app-1')).toBe('/app/app-1/logs')
    expect(logExportLogsPagePath('agent', 'agent-1')).toBe('/agents/agent-1/logs')
  })
})

describe('triggerLogExportFileDownload', () => {
  afterEach(() => {
    vi.useRealTimers()
    for (const frame of document.querySelectorAll('iframe[name^="log-export-"]')) frame.remove()
  })

  it('targets a hidden sandboxed iframe with no-referrer and removes it after cleanup', () => {
    vi.useFakeTimers()
    const clicks: Array<{
      href: string | null
      target: string | null
      rel: string | null
      referrerPolicy: string | null
    }> = []
    const onClick = (event: MouseEvent) => {
      const anchor = event.target instanceof Element ? event.target.closest('a') : null
      if (!anchor) return
      event.preventDefault()
      clicks.push({
        href: anchor.getAttribute('href'),
        target: anchor.getAttribute('target'),
        rel: anchor.getAttribute('rel'),
        referrerPolicy: anchor.getAttribute('referrerpolicy'),
      })
    }
    document.addEventListener('click', onClick, true)
    try {
      triggerLogExportFileDownload('https://storage.example.test/export.csv')
    } finally {
      document.removeEventListener('click', onClick, true)
    }

    expect(clicks).toHaveLength(1)
    const firstClick = clicks[0]
    expect(firstClick).toEqual({
      href: 'https://storage.example.test/export.csv',
      target: expect.stringMatching(/^log-export-/),
      rel: null,
      referrerPolicy: 'no-referrer',
    })
    const frameName = firstClick?.target ?? ''
    const frame = document.querySelector<HTMLIFrameElement>(`iframe[name="${frameName}"]`)
    expect(frame).not.toBeNull()
    expect(frame?.hidden).toBe(true)
    expect(frame?.getAttribute('sandbox')).toBe('allow-downloads')
    expect(frame?.getAttribute('aria-hidden')).toBe('true')
    expect(frame?.tabIndex).toBe(-1)

    vi.advanceTimersByTime(60_000)
    expect(document.querySelector(`iframe[name="${frameName}"]`)).toBeNull()
  })
})

describe('useLogExportDownload', () => {
  const ids = {
    workspaceId: 'cc92669f-d4ce-4799-8cc3-6ec9eed35c35',
    appId: '7e1a04c1-db70-4b2c-8339-a0059a999bc1',
    taskId: '01929139-f338-7ee9-9a54-0f37d0271ab4',
  }
  const fake = setupFakeApi(() => ({
    console: {
      refreshToken: {
        post: () => ({ result: 'success' }),
      },
      apps: {
        byAppId: {
          workflowLogExports: {
            byTaskId: {
              downloadUrl: {
                post: () => ({
                  download_url: `/files/log-exports/workflow/${ids.taskId}?sign=abc`,
                  expires_at: '2026-12-25T06:00:00Z',
                }),
              },
            },
          },
        },
      },
    },
  }))

  function renderDownloadHook() {
    const queryClient = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
    return renderHook(() => useLogExportDownload(), {
      wrapper: ({ children }) =>
        createElement(QueryClientProvider, { client: queryClient }, children),
    })
  }

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('shows an error toast when a post-refresh retry still returns 401 without redirecting', async () => {
    const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
    const post = fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post
    post.mockRejectedValueOnce(apiError({ status: 401, code: 'unauthorized', message: 'Expired' }))
    post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Still unauthorized' }),
    )

    const { result } = renderDownloadHook()
    await act(async () => {
      const outcome = await result.current.download({
        kind: 'workflow',
        ...ids,
      })
      expect(outcome.ok).toBe(false)
    })

    expect(errorToast).toHaveBeenCalledExactlyOnceWith('appLog.export.downloadFailed')
  })

  it('does not show a toast when 401 refresh fails and redirects to sign-in', async () => {
    const errorToast = vi.spyOn(toast, 'error').mockImplementation(() => '')
    fake.console.apps.byAppId.workflowLogExports.byTaskId.downloadUrl.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Expired' }),
    )
    fake.console.refreshToken.post.mockRejectedValueOnce(
      apiError({ status: 401, code: 'unauthorized', message: 'Refresh expired' }),
    )

    const { result } = renderDownloadHook()
    await act(async () => {
      const outcome = await result.current.download({
        kind: 'workflow',
        ...ids,
      })
      expect(outcome.ok).toBe(false)
    })

    expect(errorToast).not.toHaveBeenCalled()
  })
})
