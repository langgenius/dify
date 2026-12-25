import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { apiError } from '@/test/fake-api'
import {
  logExportDownloadErrorCode,
  logExportLogsPagePath,
  resolveLogExportDownloadUrl,
  triggerLogExportFileDownload,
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
  it('builds app and agent logs paths with optional error query param', () => {
    expect(logExportLogsPagePath('conversation', 'app-1')).toBe('/app/app-1/logs')
    expect(logExportLogsPagePath('workflow', 'app-1', 'expired')).toBe(
      '/app/app-1/logs?export_download_error=expired',
    )
    expect(logExportLogsPagePath('agent', 'agent-1', 'not_ready')).toBe(
      '/agents/agent-1/logs?export_download_error=not_ready',
    )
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
