import type {
  ConversationAnnotationFilter,
  LogExportIdentityLabel,
  WorkflowExecutionStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { DeletionSelection } from './selection'
import type { DeletionTarget } from './use-log-deletion'
import type { LogIdentityFieldProps } from '@/features/logs/filters/log-identity-picker'
import type { LogCustomDateRange } from '@/features/logs/filters/log-time-range'
import { zWorkflowTerminalStatus } from '@dify/contracts/api/console/apps/zod.gen'
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogTrigger,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { Field } from '@langgenius/dify-ui/field'
import { ORPCError } from '@orpc/client'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogSelectField } from '@/features/logs/filters/log-select-field'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'
import { useLogCountSummary } from '@/features/logs/log-counts'
import { isTimeoutError, isUnansweredRequest } from '@/service/client-error'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { LogDeletionConfirmation } from './confirmation'
import { deletionFilters } from './selection'
import { useLogDeletion } from './use-log-deletion'

type InitialFilters = {
  period: string
  customRange?: LogCustomDateRange
  identities?: LogExportIdentityLabel[]
} & (
  | {
      kind: 'conversation'
      annotation_status?: ConversationAnnotationFilter | null
      annotations: { value: ConversationAnnotationFilter; label: string; menuLabel?: string }[]
      hasAnnotationCount: boolean
    }
  | { kind: 'workflow'; status?: WorkflowExecutionStatus | 'all' | null }
  | { kind: 'agent' }
)

function isBoundedPeriod(period: string) {
  return period !== '9' && period !== 'allTime'
}

export function LogDeletionPanel<TParams extends DeletionTarget, TError>({
  active,
  initial,
  periods,
  timezone,
  ...identityField
}: Pick<LogIdentityFieldProps<TParams, TError>, 'params' | 'identityOptionsApi' | 'options'> & {
  active: boolean
  initial: InitialFilters
  periods: { value: string; label: string }[]
  timezone: string
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const describeError = useRequestErrorDescriber()
  const [selection, setSelection] = useState<DeletionSelection>(() => ({
    period: isBoundedPeriod(initial.period) ? initial.period : '',
    customRange: initial.customRange,
    identities: initial.identities ?? [],
    annotation: initial.kind === 'conversation' ? (initial.annotation_status ?? 'all') : 'all',
    status:
      initial.kind === 'workflow'
        ? (zWorkflowTerminalStatus.safeParse(initial.status).data ?? 'all')
        : 'all',
  }))

  const settled = useDebouncedValue(selection, 500)
  const kind = initial.kind
  // Drop the previous scope immediately. Only the latest settled selection may be confirmed.
  const filters = useMemo(
    () => (active && selection === settled ? deletionFilters(kind, selection, timezone) : null),
    [active, kind, selection, settled, timezone],
  )
  const { preview, create, submit } = useLogDeletion(identityField.params, filters)
  const data = create.isError || !preview.isSuccess || preview.isFetching ? undefined : preview.data
  const counts = useLogCountSummary(
    data?.log_count != null && data.row_count != null
      ? kind === 'workflow'
        ? { rows: data.log_count, rowUnit: 'runs' }
        : { conversations: data.log_count, rows: data.row_count, rowUnit: 'messages' }
      : undefined,
  )

  function changeSelection(changes: Partial<DeletionSelection>) {
    create.reset()
    setSelection((previous) => ({ ...previous, ...changes }))
  }

  if (create.isSuccess) {
    return (
      <>
        <DialogBody>
          <p role="status" className="system-sm-regular text-text-secondary">
            {t(($) => $['deletion.submitted'], { ns: 'appLog' })}
          </p>
        </DialogBody>
        <DialogFooter>
          <DialogClose render={<Button type="button" variant="secondary" />}>
            {t(($) => $['operation.close'], { ns: 'common' })}
          </DialogClose>
        </DialogFooter>
      </>
    )
  }

  const previewId = data?.preview_id
  const empty = data?.log_count === 0
  let message: string | undefined
  const error = create.error ?? preview.error
  if (error instanceof ORPCError && error.code === 'log_deletion_task_in_progress') {
    message = t(($) => $['deletion.inProgress'], { ns: 'appLog' })
  } else if (error instanceof ORPCError && error.code === 'log_deletion_preview_required') {
    message = t(($) => $['deletion.previewRequired'], { ns: 'appLog' })
  } else if (create.isError) {
    const fallback = t(($) => $['deletion.submitFailed'], { ns: 'appLog' })
    message =
      isUnansweredRequest(error) || (error instanceof ORPCError && error.status >= 500)
        ? fallback
        : describeError(error, fallback)
  } else if (
    isTimeoutError(preview.error) ||
    (error instanceof ORPCError && (error.status === 408 || error.status === 504)) ||
    data?.log_count === null ||
    data?.row_count === null
  ) {
    message = t(($) => $['deletion.timeout'], { ns: 'appLog' })
  } else if (preview.isError) {
    message = describeError(
      preview.error,
      t(($) => $['deletion.previewFailed'], { ns: 'appLog' }),
    )
  } else if (data && !empty && (!previewId || !data.target_name || data.log_count < 0)) {
    message = t(($) => $['deletion.previewRequired'], { ns: 'appLog' })
  }

  let summary = counts
  if (!selection.period || (selection === settled && !filters))
    summary = t(($) => $['deletion.selectPeriod'], { ns: 'appLog' })
  else if (empty) summary = t(($) => $['deletion.noMatches'], { ns: 'appLog' })
  else if (!counts) summary = t(($) => $['export.loading'], { ns: 'appLog' })

  return (
    <>
      <DialogBody className="space-y-4">
        <div className="space-y-1">
          <LogTimeRangePicker
            variant="field"
            value={selection}
            options={periods.filter(({ value }) => isBoundedPeriod(value))}
            placeholder={t(($) => $['deletion.selectPeriod'], { ns: 'appLog' })}
            timezone={timezone}
            onChange={changeSelection}
          />
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['language.timezone'], { ns: 'common' })} · {timezone}
          </p>
        </div>
        {initial.kind === 'conversation' && (
          <LogSelectField
            label={t(($) => $['filter.annotationStatus'], { ns: 'appLog' })}
            value={selection.annotation}
            items={initial.annotations}
            disabled={!initial.hasAnnotationCount}
            onChange={(annotation) => changeSelection({ annotation })}
          />
        )}
        {initial.kind === 'workflow' && (
          <LogSelectField
            label={t(($) => $['table.header.status'], { ns: 'appLog' })}
            value={selection.status}
            items={[
              { value: 'all', label: t(($) => $['deletion.allTerminal'], { ns: 'appLog' }) },
              ...zWorkflowTerminalStatus.options.map((value) => ({
                value,
                label: t(($) => $[`status.${value}`], { ns: 'appLog' }),
              })),
            ]}
            onChange={(status) => changeSelection({ status })}
          />
        )}
        <Field>
          <LogIdentityField
            {...identityField}
            variant="field"
            value={selection.identities}
            onValueChange={(identities) => changeSelection({ identities })}
          />
        </Field>
        <div className="flex items-center gap-2 rounded-xl bg-background-section p-3">
          <p
            role={message ? 'alert' : 'status'}
            className="flex-1 system-sm-semibold text-text-secondary"
          >
            {message ?? summary}
          </p>
          {message && filters && (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                create.reset()
                void preview.refetch()
              }}
            >
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          )}
        </div>
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="secondary" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        {!message && !empty && counts && data && previewId && filters ? (
          <AlertDialog
            onOpenChange={(open, details) => {
              if (!open && create.isPending) details.cancel()
            }}
          >
            <AlertDialogTrigger
              render={<Button type="button" variant="primary" tone="destructive" />}
            >
              {t(($) => $['deletion.deleteLogs'], { ns: 'appLog' })}
            </AlertDialogTrigger>
            <AlertDialogContent>
              <LogDeletionConfirmation
                targetName={data.target_name}
                filters={filters}
                identities={selection.identities}
                timezone={timezone}
                counts={counts}
                pending={create.isPending}
                onConfirm={(name) => submit({ preview_id: previewId, confirmation_name: name })}
              />
            </AlertDialogContent>
          </AlertDialog>
        ) : (
          <Button type="button" variant="primary" tone="destructive" disabled>
            {t(($) => $['deletion.deleteLogs'], { ns: 'appLog' })}
          </Button>
        )}
      </DialogFooter>
    </>
  )
}
