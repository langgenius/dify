import type {
  ConversationAnnotationFilter,
  LogExportIdentityLabel,
  WorkflowExecutionStatus,
  WorkflowTerminalStatus,
} from '@dify/contracts/api/console/apps/types.gen'
import type { LogIdentityFieldProps } from '@/features/logs/filters/log-identity-picker'
import type { LogCustomDateRange } from '@/features/logs/filters/log-time-range'
import { zWorkflowTerminalStatus } from '@dify/contracts/api/console/apps/zod.gen'
import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { Field } from '@langgenius/dify-ui/field'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LogIdentityField } from '@/features/logs/filters/log-identity-picker'
import { LogSelectField } from '@/features/logs/filters/log-select-field'
import { LogTimeRangePicker } from '@/features/logs/filters/log-time-range-picker'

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

export function LogDeletionPanel<TParams extends Record<string, string>, TError>({
  initial,
  periods,
  timezone,
  ...identityField
}: Pick<LogIdentityFieldProps<TParams, TError>, 'params' | 'identityOptionsApi' | 'options'> & {
  initial: InitialFilters
  periods: { value: string; label: string }[]
  timezone: string
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const [range, setRange] = useState(() => ({
    period: isBoundedPeriod(initial.period) ? initial.period : '',
    customRange: initial.customRange,
  }))
  const [identities, setIdentities] = useState(initial.identities ?? [])
  const [annotation, setAnnotation] = useState<ConversationAnnotationFilter>(
    initial.kind === 'conversation' ? (initial.annotation_status ?? 'all') : 'all',
  )
  const [status, setStatus] = useState<WorkflowTerminalStatus | 'all'>(() =>
    initial.kind === 'workflow'
      ? (zWorkflowTerminalStatus.safeParse(initial.status).data ?? 'all')
      : 'all',
  )

  return (
    <>
      <DialogBody className="space-y-4">
        {initial.kind === 'agent' && (
          <p className="system-sm-regular text-text-secondary">
            {t(($) => $['deletion.agentScope'], { ns: 'appLog' })}
          </p>
        )}
        <div className="space-y-1">
          <LogTimeRangePicker
            variant="field"
            value={range}
            options={periods.filter(({ value }) => isBoundedPeriod(value))}
            placeholder={t(($) => $['deletion.selectPeriod'], { ns: 'appLog' })}
            timezone={timezone}
            onChange={({ period, customRange }) => setRange({ period, customRange })}
          />
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['language.timezone'], { ns: 'common' })} · {timezone}
          </p>
        </div>
        {initial.kind === 'conversation' && (
          <LogSelectField
            label={t(($) => $['filter.annotationStatus'], { ns: 'appLog' })}
            value={annotation}
            items={initial.annotations}
            disabled={!initial.hasAnnotationCount}
            onChange={setAnnotation}
          />
        )}
        {initial.kind === 'workflow' && (
          <LogSelectField
            label={t(($) => $['table.header.status'], { ns: 'appLog' })}
            value={status}
            items={[
              { value: 'all', label: t(($) => $['deletion.allTerminal'], { ns: 'appLog' }) },
              ...zWorkflowTerminalStatus.options.map((value) => ({
                value,
                label: t(($) => $[`status.${value}`], { ns: 'appLog' }),
              })),
            ]}
            onChange={setStatus}
          />
        )}
        <Field>
          <LogIdentityField
            {...identityField}
            variant="field"
            value={identities}
            onValueChange={setIdentities}
          />
        </Field>
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="secondary" />}>
          {t(($) => $['operation.close'], { ns: 'common' })}
        </DialogClose>
      </DialogFooter>
    </>
  )
}
