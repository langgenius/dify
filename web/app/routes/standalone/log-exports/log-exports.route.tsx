import type { LogExportDownloadErrorCode } from '@/features/log-export/download-error'
import type { LogExportKind } from '@/features/log-export/types'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useMutation } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useParams } from 'react-router'
import { validate as isUuid } from 'uuid'
import { toast } from '@/app/notifications'
import { logExportLogsPagePath, useLogExportDownload } from '@/features/log-export/download'
import { logExportDownloadErrorKey } from '@/features/log-export/download-error'
import { consoleQuery } from '@/service/console'
import { isErrorHandled } from '@/service/handled-error'
import { getHttpErrorStatus } from '@/service/http-error'
import { getErrorMessage } from '@/utils/error-message'
import { basePath } from '@/utils/var'

type DownloadPageState =
  | { status: 'loading' }
  | { status: 'ready' }
  | { status: 'error'; code: LogExportDownloadErrorCode }

type ParsedLogExportTarget = {
  workspaceId: string
  kind: LogExportKind
  appId: string
  taskId: string
}

function isLogExportKind(value: string | undefined): value is LogExportKind {
  return value === 'conversation' || value === 'workflow' || value === 'agent'
}

function parseLogExportParams(params: {
  workspaceId?: string
  kind?: string
  appId?: string
  taskId?: string
}): ParsedLogExportTarget | null {
  const { workspaceId, kind, appId, taskId } = params
  if (
    !workspaceId ||
    !appId ||
    !taskId ||
    !isUuid(workspaceId) ||
    !isUuid(appId) ||
    !isUuid(taskId) ||
    !isLogExportKind(kind)
  )
    return null

  return {
    workspaceId: workspaceId.toLowerCase(),
    kind,
    appId: appId.toLowerCase(),
    taskId: taskId.toLowerCase(),
  }
}

function LogExportDownloadCard({ target }: { target: ParsedLogExportTarget }) {
  const { t } = useTranslation(['appLog', 'common'])
  const { download, pending: downloading } = useLogExportDownload()
  const [state, setState] = useState<DownloadPageState>({ status: 'loading' })
  const startedRef = useRef(false)
  const mountedRef = useRef(true)
  const openLogsInFlightRef = useRef(false)
  const { workspaceId, kind, appId, taskId } = target
  const logsPath = logExportLogsPagePath(kind, appId)

  const {
    mutateAsync: switchWorkspace,
    isPending: isSwitchingWorkspace,
    isSuccess: didSwitchWorkspace,
  } = useMutation(
    consoleQuery.workspaces.switch.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const openingLogs = isSwitchingWorkspace || didSwitchWorkspace

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const runDownload = useCallback(async () => {
    const outcome = await download({ workspaceId, kind, appId, taskId }, { silent: true })
    if (outcome.ok) {
      setState({ status: 'ready' })
      return
    }
    if (outcome.aborted) return
    // When baseFetch redirected to /signin?redirect_url=..., keep the loading state until navigation completes.
    if (getHttpErrorStatus(outcome.error) === 401 && isErrorHandled(outcome.error)) return
    setState({ status: 'error', code: outcome.code })
  }, [appId, download, kind, taskId, workspaceId])

  useEffect(() => {
    if (startedRef.current) return
    startedRef.current = true
    void runDownload()
  }, [runDownload])

  const handleOpenLogs = useCallback(async () => {
    if (openLogsInFlightRef.current || openingLogs) return
    openLogsInFlightRef.current = true
    try {
      await switchWorkspace({ body: { tenant_id: workspaceId } })
      if (!mountedRef.current) return
      window.location.assign(`${basePath}${logsPath}`)
    } catch (error) {
      openLogsInFlightRef.current = false
      if (!mountedRef.current || isErrorHandled(error)) return
      toast.error(
        getErrorMessage(error) ?? t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
      )
    }
  }, [logsPath, openingLogs, switchWorkspace, t, workspaceId])

  return (
    <>
      <div>
        <p
          role="status"
          className={
            state.status === 'loading'
              ? 'system-sm-regular text-text-secondary'
              : state.status === 'ready'
                ? 'system-sm-medium text-text-primary'
                : 'sr-only'
          }
        >
          {state.status === 'loading'
            ? t(($) => $['export.loading'], { ns: 'appLog' })
            : state.status === 'ready'
              ? t(($) => $['export.progressReady'], { ns: 'appLog' })
              : ''}
        </p>

        {state.status === 'error' && (
          <p role="alert" className="system-sm-medium text-text-destructive">
            {t(($) => $[logExportDownloadErrorKey(state.code)], { ns: 'appLog' })}
          </p>
        )}
      </div>

      {state.status !== 'loading' && (
        <div className="flex flex-wrap gap-2 pt-2">
          <Button
            type="button"
            variant="primary"
            loading={downloading}
            onClick={() => {
              void runDownload()
            }}
          >
            {state.status === 'ready' && <span className="i-ri-download-line size-4" aria-hidden />}
            {t(($) => $[state.status === 'ready' ? 'operation.download' : 'operation.retry'], {
              ns: 'common',
            })}
          </Button>
          <Button
            type="button"
            variant="secondary"
            loading={openingLogs}
            onClick={() => {
              void handleOpenLogs()
            }}
          >
            {t(($) => $.title, { ns: 'appLog' })}
          </Button>
        </div>
      )}
    </>
  )
}

export function Component() {
  const { t } = useTranslation(['appLog', 'common'])
  const rawParams = useParams<{
    workspaceId: string
    kind: string
    appId: string
    taskId: string
  }>()
  const target = parseLogExportParams(rawParams)

  return (
    <main className="flex min-h-screen items-center justify-center bg-background-body p-6">
      <div className="w-full max-w-md space-y-4 rounded-2xl border border-divider-subtle bg-components-panel-bg p-6 shadow-sm">
        <h1 className="title-xl-semi-bold text-text-primary">
          {t(($) => $['export.title'], { ns: 'appLog' })}
        </h1>
        {target ? (
          <LogExportDownloadCard
            key={`${target.workspaceId}:${target.kind}:${target.appId}:${target.taskId}`}
            target={target}
          />
        ) : (
          <>
            <p role="alert" className="system-sm-medium text-text-destructive">
              {t(($) => $['export.downloadExpired'], { ns: 'appLog' })}
            </p>
            <div className="flex flex-wrap gap-2 pt-2">
              <Link to="/" className={cn(buttonVariants({ variant: 'secondary' }))}>
                {t(($) => $['operation.back'], { ns: 'common' })}
              </Link>
            </div>
          </>
        )}
      </div>
    </main>
  )
}
