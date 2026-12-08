'use client'

import type {
  EndUserConnectionCreatePayload,
  ProviderConfigResponse,
} from '@dify/contracts/api/web/types.gen'
import type { RequiredConnectionService } from './required-services'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { ORPCError } from '@orpc/client'
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SchemaFormFields } from '@/app/components/base/schema-form/schema-fields'
import { useSchemaFormValues } from '@/app/components/base/schema-form/use-schema-form-values'
import { areRequiredSchemaFieldsFilled } from '@/app/components/base/schema-form/utils'
import { toast } from '@/app/notifications'
import { isAbortError } from '@/service/client-error'
import { selectCredentialFormSchema } from '@/service/console/plugin-auth-select'
import ConnectionReadme from './connection-readme'

export type ApiKeyValues = {
  name: string
  credentials: EndUserConnectionCreatePayload['credentials']
}

export type ApiKeyFormProps = {
  mode: 'add' | 'replace'
  schemas: ProviderConfigResponse[]
  connectionName?: string
  readmeService?: RequiredConnectionService
  onSave: (values: ApiKeyValues) => void | Promise<void>
  onClose: () => void
  onSavingChange?: (saving: boolean) => void
  disabled?: boolean
}

export function ApiKeyForm({
  mode,
  schemas,
  connectionName = '',
  readmeService,
  onSave,
  onClose,
  onSavingChange,
  disabled = false,
}: ApiKeyFormProps) {
  const { t } = useTranslation(['share', 'plugin', 'common'])
  const [saving, setSaving] = useState(false)
  const [name, setName] = useState(connectionName)
  const [credentialRejection, setCredentialRejection] = useState<{
    credentials: ApiKeyValues['credentials']
    message: string
  } | null>(null)
  const savingRef = useRef(false)
  const formId = useId()
  const nameLabel = t(($) => $['auth.authorizationName'], { ns: 'plugin' })
  const formSchemas = useMemo(() => schemas.map(selectCredentialFormSchema), [schemas])
  const { values: credentials, handleValueChange } = useSchemaFormValues(formSchemas)
  const credentialsInvalid = credentialRejection?.credentials === credentials
  const complete = areRequiredSchemaFieldsFilled(formSchemas, credentials, { trimStrings: true })

  const save = async () => {
    if (disabled || savingRef.current || credentialsInvalid || !complete) return
    savingRef.current = true
    setSaving(true)
    onSavingChange?.(true)
    setCredentialRejection(null)
    let saved = false
    try {
      await onSave({ name: name.trim(), credentials })
      saved = true
    } catch (error) {
      if (isAbortError(error)) return
      const message =
        error instanceof ORPCError && error.message !== error.code
          ? error.message.trim()
          : undefined
      if (error instanceof ORPCError && error.code === 'connection_credentials_invalid') {
        setCredentialRejection({
          credentials,
          message: message || t(($) => $['connections.apiKeys.validationError'], { ns: 'share' }),
        })
      } else {
        toast.error(message || t(($) => $['api.actionFailed'], { ns: 'common' }))
      }
    } finally {
      savingRef.current = false
      setSaving(false)
      onSavingChange?.(false)
    }
    if (saved) onClose()
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {mode === 'add'
            ? t(($) => $['connections.setup.addApiKey'], { ns: 'share' })
            : t(($) => $['connections.apiKeys.replaceTitle'], { ns: 'share' })}
        </DialogTitle>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={saving}
        />
      </DialogHeader>
      <DialogBody className="space-y-5">
        {readmeService && <ConnectionReadme service={readmeService} />}
        <Form
          id={formId}
          validationMode="onBlur"
          className="space-y-4"
          onFormSubmit={() => void save()}
        >
          <Field name="__authorization_name__" disabled={disabled || saving}>
            <FieldLabel>{nameLabel}</FieldLabel>
            <Input value={name} autoComplete="off" onValueChange={setName} />
          </Field>
          <SchemaFormFields
            schemas={formSchemas}
            values={credentials}
            onValueChange={handleValueChange}
            disabled={disabled || saving}
            trimRequiredStrings
            labelClassName="h-6 mb-1"
          />
        </Form>
        {credentialsInvalid && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {credentialRejection.message}
          </p>
        )}
      </DialogBody>
      <DialogFooter>
        <Button disabled={saving} onClick={onClose}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </Button>
        <Button
          type="submit"
          form={formId}
          variant="primary"
          disabled={disabled || credentialsInvalid || !complete}
          loading={saving}
        >
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </DialogFooter>
    </>
  )
}
