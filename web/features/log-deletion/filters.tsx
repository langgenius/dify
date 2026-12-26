import type {
  ConversationAnnotationFilter,
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
  WorkflowExecutionStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { RefObject } from 'react'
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
import { LogPreviewSummary } from '@/features/logs/log-preview-summary'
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
  | { kind: 'agent'; referenceTime: number }
)

function isBoundedPeriod(period: string) {
  return period !== '9' && period !== 'allTime'
}

export type LogDeletionFilterProps<TParams extends DeletionTarget, TError> = Pick<
  LogIdentityFieldProps<TParams, TError>,
  'identityOptionsApi' | 'options'
> & {
  initial: InitialFilters
  periods: { value: string; label: string }[]
}

export function LogDeletionPanel<TParams extends DeletionTarget, TError>({
  active,
  onSubmitted,
  titleRef,
  latestTaskId,
  initial,
  periods,
  timezone,
  ...identityField
}: LogDeletionFilterProps<TParams, TError> & {
  params: TParams
  timezone: string
  active: boolean
  titleRef: RefObject<HTMLHeadingElement | null>
  latestTaskId?: string
  onSubmitted: (task: LogDeletionTaskResponse, identities: LogExportIdentityLabel[]) => void
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const describeError = useRequestErrorDescriber()
  const [confirming, setConfirming] = useState(false)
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
  const referenceTime = initial.kind === 'agent' ? initial.referenceTime : undefined
  // Drop the previous scope immediately. Only the latest settled selection may be confirmed.
  const filters = useMemo(
    () =>
      active && selection === settled
        ? deletionFilters(kind, selection, timezone, referenceTime)
        : null,
    [active, kind, selection, settled, timezone, referenceTime],
  )
  const { preview, create, submit, task } = useLogDeletion(
    identityField.params,
    filters,
    latestTaskId,
  )
  const data = preview.isSuccess && !preview.isFetching ? preview.data : undefined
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

  function retryPreview() {
    create.reset()
    void preview.refetch()
  }

  const previewId = data?.preview_id
  const empty = data?.log_count === 0
  let message: string | undefined
  const error = task ? null : (create.error ?? preview.error)
  if (error instanceof ORPCError && error.code === 'log_deletion_preview_required') {
    message = t(($) => $['deletion.previewRequired'], { ns: 'appLog' })
  } else if (create.isError && !task) {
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
        <LogTimeRangePicker
          variant="field"
          value={selection}
          options={periods.filter(({ value }) => isBoundedPeriod(value))}
          placeholder={t(($) => $['deletion.selectPeriod'], { ns: 'appLog' })}
          timezone={timezone}
          onChange={changeSelection}
        />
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
        <LogPreviewSummary
          summary={summary}
          error={message}
          retrying={preview.isFetching}
          onRetry={filters ? retryPreview : undefined}
        />
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="secondary" />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <AlertDialog
          open={confirming && !create.isSuccess && !create.isError}
          onOpenChange={(open, details) => {
            if (!open && create.isPending) return details.cancel()
            setConfirming(open)
          }}
          onOpenChangeComplete={(open) => {
            if (open) return
            setConfirming(false)
            if (task) onSubmitted(task, selection.identities)
          }}
        >
          <AlertDialogTrigger
            disabled={!create.isIdle || !!message || empty || !counts || !previewId || !filters}
            render={<Button type="button" variant="primary" tone="destructive" />}
          >
            {t(($) => $['deletion.deleteLogs'], { ns: 'appLog' })}
          </AlertDialogTrigger>
          <AlertDialogContent finalFocus={create.isIdle ? undefined : titleRef}>
            {counts && data && previewId && filters && (
              <LogDeletionConfirmation
                targetName={data.target_name}
                filters={filters}
                identities={selection.identities}
                timezone={timezone}
                counts={counts}
                pending={!create.isIdle}
                onConfirm={(name) => submit({ preview_id: previewId, confirmation_name: name })}
              />
            )}
          </AlertDialogContent>
        </AlertDialog>
      </DialogFooter>
    </>
  )
}
