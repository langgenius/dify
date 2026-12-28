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
import { LogDeletionScope } from './scope'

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
  const [name, setName] = useState('')
  const matches = name.length > 0 && name === targetName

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
          <LogDeletionScope filters={filters} identities={identities} timezone={timezone} />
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
