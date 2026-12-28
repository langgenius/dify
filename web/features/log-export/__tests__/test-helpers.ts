import type { LogExportKind } from '../types'
import { logExportSubmissionStorageKey } from '../submission-storage'

export const logExportAccountId = '3b2c8333-0192-48e2-a2ae-1823f9f6ec79'

export const logExportResultDismissHandlers = {
  results: { byExportKind: { byTargetId: { byTaskId: { delete: () => undefined } } } },
}

export type CapturedLogExportDownload = {
  href: string
  target: string | null
  rel: string | null
  referrerPolicy: string | null
  frame: { hidden: boolean; sandbox: string | null } | null
}

const CAPTURED_DOWNLOAD_RE =
  /^(?:https:\/\/storage\.example\.test\/|\/files\/log-exports\/|http:\/\/localhost:5001\/files\/log-exports\/)/

export function mockLogExportDownloadHref(kind: LogExportKind, appId: string, taskId: string) {
  return `https://storage.example.test/${kind}/${appId}/${taskId}.csv`
}

export function mockLogExportDownloadUrlResponse(
  kind: LogExportKind,
  appId: string,
  taskId: string,
) {
  return {
    download_url: mockLogExportDownloadHref(kind, appId, taskId),
    expires_at: '2026-12-25T06:00:00Z',
  }
}

export function expectedLogExportDownload(
  kind: LogExportKind,
  appId: string,
  taskId: string,
): CapturedLogExportDownload
export function expectedLogExportDownload(href: string): CapturedLogExportDownload
export function expectedLogExportDownload(
  kindOrHref: string,
  appId?: string,
  taskId?: string,
): CapturedLogExportDownload {
  const href =
    appId && taskId
      ? mockLogExportDownloadHref(kindOrHref as LogExportKind, appId, taskId)
      : kindOrHref
  return {
    href,
    target: expect.stringMatching(/^log-export-/),
    rel: null,
    referrerPolicy: 'no-referrer',
    frame: { hidden: true, sandbox: 'allow-downloads' },
  }
}

export function conversationDownloadUrlHandler() {
  return {
    post: ({ params }: { params: { app_id: string; task_id: string } }) =>
      mockLogExportDownloadUrlResponse('conversation', params.app_id, params.task_id),
  }
}

export function clearLogExportSubmissionStorage(
  workspaceId: string,
  kind: LogExportKind,
  targetId: string,
) {
  const key = logExportSubmissionStorageKey(workspaceId, kind, targetId)
  if (key) sessionStorage.removeItem(key)
}

export function captureLogExportDownloads() {
  const requests: CapturedLogExportDownload[] = []
  const capturedFrames = new Set<HTMLIFrameElement>()
  const recordDownload = (event: MouseEvent) => {
    const anchor = event.target instanceof Element ? event.target.closest('a') : null
    const href = anchor?.getAttribute('href')
    if (!anchor || !href || !CAPTURED_DOWNLOAD_RE.test(href)) return
    event.preventDefault()
    const target = anchor.getAttribute('target')
    const iframe = target
      ? Array.from(document.querySelectorAll('iframe')).find((frame) => frame.name === target)
      : undefined
    if (iframe) capturedFrames.add(iframe)
    requests.push({
      href,
      target,
      rel: anchor.getAttribute('rel'),
      referrerPolicy: anchor.getAttribute('referrerpolicy'),
      frame: iframe
        ? { hidden: iframe.hidden === true, sandbox: iframe.getAttribute('sandbox') }
        : null,
    })
  }
  document.addEventListener('click', recordDownload, true)
  onTestFinished(() => {
    document.removeEventListener('click', recordDownload, true)
    for (const frame of capturedFrames) frame.remove()
    capturedFrames.clear()
  })
  return requests
}

export function useFakeLogExportTimers() {
  onTestFinished(() => void vi.useRealTimers())
  vi.useFakeTimers({
    shouldAdvanceTime: true,
    toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval'],
  })
  return (ms = 1_500) => vi.advanceTimersByTimeAsync(ms)
}
