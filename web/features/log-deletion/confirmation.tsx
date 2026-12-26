import type {
  LogDeletionTaskResponse,
  LogExportIdentityLabel,
} from '@dify/contracts/api/console/apps/types.gen'
import {
  AlertDialogBody,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { formatLocalizedDateTime } from '@/features/log-export/utils'

const annotationLabels = {
  all: 'filter.annotation.all',
  annotated: 'filter.annotated',
  not_annotated: 'filter.annotation.not_annotated',
} as const

// Mounted inside AlertDialogContent so closing the confirmation clears the typed name.
export function LogDeletionConfirmation({
  targetName,
  filters,
  identities,
  timezone,
  counts,
  pending,
  onConfirm,
}: {
  targetName: string
  filters: LogDeletionTaskResponse['filters']
  identities: LogExportIdentityLabel[]
  timezone: string
  counts: string
  pending: boolean
  onConfirm: (name: string) => void
}) {
  const { t } = useTranslation(['appLog', 'common'])
  const locale = useLocale()
  const [name, setName] = useState('')
  const matches = name.length > 0 && name === targetName
  const start = filters.log_kind === 'workflow' ? filters.created_at__after : filters.start
  const end = filters.log_kind === 'workflow' ? filters.created_at__before : filters.end
  const status = filters.log_kind === 'workflow' ? filters.status : null
  const userLabels = identities.map(({ source, label, id }) => {
    const type = source === 'end-user' ? 'filter.identityEndUser' : 'filter.identityAccount'
    return `${label || id} (${t(($) => $[type], { ns: 'appLog' })})`
  })

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (matches && !pending) onConfirm(name)
      }}
    >
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['deletion.confirmTitle'], { ns: 'appLog' })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {t(
            ($) =>
              $[
                filters.log_kind === 'workflow'
                  ? 'deletion.workflowWarning'
                  : 'deletion.conversationWarning'
              ],
            { ns: 'appLog' },
          )}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogBody className="space-y-4">
        <div className="space-y-2 rounded-xl bg-background-section p-3 system-sm-regular wrap-anywhere text-text-secondary">
          <p className="system-sm-semibold text-text-primary" translate="no">
            {targetName}
          </p>
          <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5">
            <dt>{t(($) => $['filter.timeRange'], { ns: 'appLog' })}</dt>
            <dd>
              {t(($) => $['export.lastRange'], {
                ns: 'appLog',
                start: formatLocalizedDateTime(start, locale, timezone),
                end: formatLocalizedDateTime(end, locale, timezone),
              })}{' '}
              ({timezone})
            </dd>
            <dt>{t(($) => $['table.header.endUser'], { ns: 'appLog' })}</dt>
            <dd>
              {userLabels.length
                ? new Intl.ListFormat(locale).format(userLabels)
                : t(($) => $['filter.identitiesAll'], { ns: 'appLog' })}
            </dd>
            {filters.log_kind === 'conversation' && (
              <>
                <dt>{t(($) => $['filter.annotationStatus'], { ns: 'appLog' })}</dt>
                <dd>
                  {t(($) => $[annotationLabels[filters.annotation_status]], { ns: 'appLog' })}
                </dd>
              </>
            )}
            {filters.log_kind === 'workflow' && (
              <>
                <dt>{t(($) => $['table.header.status'], { ns: 'appLog' })}</dt>
                <dd>
                  {status
                    ? t(($) => $[`status.${status}`], { ns: 'appLog' })
                    : t(($) => $['deletion.allTerminal'], { ns: 'appLog' })}
                </dd>
              </>
            )}
          </dl>
          {filters.log_kind === 'agent' && (
            <p>{t(($) => $['deletion.agentScope'], { ns: 'appLog' })}</p>
          )}
          <p className="system-sm-semibold text-text-destructive">
            {t(($) => $['deletion.estimated'], { ns: 'appLog', counts })}
          </p>
        </div>
        <div className="space-y-1 system-xs-regular text-text-secondary">
          <p>{t(($) => $['deletion.filesWarning'], { ns: 'appLog' })}</p>
          <p>{t(($) => $['deletion.exportWarning'], { ns: 'appLog' })}</p>
        </div>
        <Field name="confirmation_name">
          <FieldLabel className="wrap-anywhere whitespace-pre-wrap">
            {t(($) => $['deletion.confirmName'], { ns: 'appLog', name: targetName })}
          </FieldLabel>
          <InputGroup>
            <InputGroupInput
              autoComplete="off"
              spellCheck={false}
              value={name}
              onValueChange={setName}
              readOnly={pending}
            />
          </InputGroup>
        </Field>
      </AlertDialogBody>
      <AlertDialogFooter>
        <AlertDialogCancelButton type="button" disabled={pending}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </AlertDialogCancelButton>
        <AlertDialogConfirmButton type="submit" loading={pending} disabled={!matches || pending}>
          {t(($) => $['deletion.permanent'], { ns: 'appLog' })}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </form>
  )
}
