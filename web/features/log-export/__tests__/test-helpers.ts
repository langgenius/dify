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
  frame: { hidden: boolean; sandbox: string | null } | null
}

export function expectedAutoLogExportDownload(href: string) {
  return {
    href: `${href}?auto_download=1`,
    target: expect.stringMatching(/^log-export-/),
    rel: null,
    frame: { hidden: true, sandbox: 'allow-same-origin allow-downloads' },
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
  const recordDownload = (event: MouseEvent) => {
    const anchor = event.target instanceof Element ? event.target.closest('a') : null
    const href = anchor?.getAttribute('href')
    if (!anchor || !href?.startsWith('/log-exports/')) return
    event.preventDefault()
    const target = anchor.getAttribute('target')
    const iframe = target
      ? Array.from(document.querySelectorAll('iframe')).find((frame) => frame.name === target)
      : undefined
    requests.push({
      href,
      target,
      rel: anchor.getAttribute('rel'),
      frame: iframe
        ? { hidden: iframe.hidden === true, sandbox: iframe.getAttribute('sandbox') }
        : null,
    })
  }
  document.addEventListener('click', recordDownload, true)
  onTestFinished(() => document.removeEventListener('click', recordDownload, true))
  return requests
}
