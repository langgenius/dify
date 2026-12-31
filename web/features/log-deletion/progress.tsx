import type {
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import type { DeletionTarget } from './use-log-deletion'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogProgressBar } from '@/features/logs/log-progress-bar'
import { consoleQuery } from '@/service/console'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { LogDeletionScope } from './scope'
import { isDeletionActive, useDeletionCounts, useDeletionStatus } from './task-display'

const cancelOptions = { meta: { errorToast: false }, retry: false, networkMode: 'always' } as const

export function LogDeletionProgress({
  task,
  params,
  identities,
  timezone,
}: {
  task: LogDeletionTaskResponse
  params: DeletionTarget
  identities?: LogExportIdentityLabel[]
  timezone: string
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const [confirming, setConfirming] = useState(false)
  const appCancel = useMutation(
    consoleQuery.apps.byAppId.logDeletions.byTaskId.cancel.post.mutationOptions(cancelOptions),
  )
  const agentCancel = useMutation(
    consoleQuery.agent.byAgentId.logDeletions.byTaskId.cancel.post.mutationOptions(cancelOptions),
  )
  const cancel = 'agent_id' in params ? agentCancel : appCancel
  const stopError = useRequestErrorMessage(
    cancel.error,
    t(($) => $['deletion.stopFailed'], { ns: 'appLog' }),
  )
  function stop() {
    setConfirming(false)
    const task_id = task.task_id
    if ('agent_id' in params) agentCancel.mutate({ params: { ...params, task_id } })
    else appCancel.mutate({ params: { ...params, task_id } })
  }

  const active = isDeletionActive(task)
  const canStop = active && !task.cancel_requested
  const status = useDeletionStatus(task)
  const counts = useDeletionCounts(task)
  // The preview is an estimate of eligible logs. Skipped logs are outside that estimate.
  const progress =
    task.status === 'completed'
      ? 100
      : task.status === 'processing' && task.estimated_count && task.estimated_count > 0
        ? Math.min(99, Math.floor((100 * task.deleted_log_count) / task.estimated_count))
        : undefined
  return (
    <>
      <DialogBody className="space-y-4">
        <div className="space-y-2">
          <div role="status" className="flex flex-wrap items-center justify-between gap-2">
            <span className="system-sm-semibold text-text-primary">{status}</span>
            <span className="system-xs-regular text-text-secondary">{counts}</span>
          </div>
          {(active || task.status === 'completed') && (
            <LogProgressBar
              label={t(($) => $['deletion.deleteLogs'], { ns: 'appLog' })}
              rows={counts}
              percentage={progress}
            />
          )}
          {active && (
            <p className="system-xs-regular text-text-tertiary">
              {t(
                ($) => $[task.cancel_requested ? 'deletion.stoppingHint' : 'deletion.background'],
                { ns: 'appLog' },
              )}
            </p>
          )}
          {task.status === 'canceled' && (
            <p className="system-xs-regular text-text-tertiary">
              {t(($) => $['deletion.canceledHint'], { ns: 'appLog' })}
            </p>
          )}
          {task.status === 'failed' && task.error_message && (
            <p role="alert" className="system-sm-regular wrap-anywhere text-text-destructive">
              {task.error_message}
            </p>
          )}
          {canStop && stopError && (
            <p role="alert" className="system-sm-regular text-text-destructive">
              {stopError}
            </p>
          )}
        </div>
        <div className="rounded-xl bg-background-section p-3 system-sm-regular text-text-secondary">
          <LogDeletionScope filters={task.filters} identities={identities} timezone={timezone} />
        </div>
      </DialogBody>
      <DialogFooter>
        <AlertDialog open={canStop && confirming} onOpenChange={setConfirming}>
          {canStop && (
            <AlertDialogTrigger
              render={
                <Button
                  type="button"
                  variant="secondary"
                  tone="destructive"
                  loading={cancel.isPending}
                />
              }
            >
              {t(($) => $['deletion.stop'], { ns: 'appLog' })}
            </AlertDialogTrigger>
          )}
          <AlertDialogContent
            finalFocus={canStop && !cancel.isPending ? undefined : closeButtonRef}
          >
            <AlertDialogHeader>
              <AlertDialogTitle>
                {t(($) => $['deletion.stopTitle'], { ns: 'appLog' })}
              </AlertDialogTitle>
              <AlertDialogDescription>
                {t(($) => $['deletion.stopWarning'], { ns: 'appLog' })}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton>
                {t(($) => $['operation.cancel'], { ns: 'common' })}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton onClick={stop}>
                {t(($) => $['deletion.stop'], { ns: 'appLog' })}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
        <DialogClose ref={closeButtonRef} render={<Button type="button" variant="primary" />}>
          {t(($) => $['operation.close'], { ns: 'common' })}
        </DialogClose>
      </DialogFooter>
    </>
  )
}
