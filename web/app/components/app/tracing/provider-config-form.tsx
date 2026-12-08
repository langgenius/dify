'use client'

import type { ReactNode, RefObject } from 'react'
import type { ConfigurableTracingProvider, TracingProviderField } from './providers'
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
import {
  DialogBody,
  DialogClose,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Field, FieldDescription, FieldError, FieldLabel } from '@langgenius/dify-ui/field'
import { Form } from '@langgenius/dify-ui/form'
import { Input } from '@langgenius/dify-ui/input'
import { Separator } from '@langgenius/dify-ui/separator'
import { useTranslation } from 'react-i18next'
import { SecretInput } from '@/app/components/base/secret-input'
import { tracingProviders } from './providers'

type ProviderRemoval = {
  inUse: boolean
  pending: boolean
  error?: string
  onConfirm: () => void
  onDismiss?: () => void
}

type ProviderConfigFormProps = {
  provider: ConfigurableTracingProvider
  defaultValues: Record<string, string>
  configuredSecrets: readonly string[]
  pending: boolean
  firstInputRef?: RefObject<HTMLInputElement | null>
  onDestinationChange?: (name: string, value: string) => void
  maskSecrets?: boolean
  onSave: (values: Record<string, string>) => void
  removal?: ProviderRemoval
  children?: ReactNode
  footer?: ReactNode
}

export function ProviderConfigForm({
  provider,
  defaultValues,
  configuredSecrets,
  pending,
  firstInputRef,
  onDestinationChange,
  maskSecrets,
  onSave,
  removal,
  children,
  footer,
}: ProviderConfigFormProps) {
  const { t } = useTranslation(['app', 'common'])
  const providerTitle = t(($) => $[`tracing.${provider}.title`], { ns: 'app' })
  const fields: readonly TracingProviderField[] = tracingProviders[provider].fields

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['tracing.configProvider.title'], { ns: 'app' })}
          {providerTitle}
        </DialogTitle>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
          disabled={pending}
        />
      </DialogHeader>
      <Form<Record<string, string>> autoComplete="off" className="contents" onFormSubmit={onSave}>
        <DialogBody>
          <div className="space-y-4">
            {fields.map((field, index) => {
              const { label, description } = field
              const labelText =
                typeof label === 'string' ? label : t(($) => $[label.key], { ns: 'app' })
              const keepsSavedSecret = field.secret && configuredSecrets.includes(field.name)
              const required = field.required && !keepsSavedSecret
              const inputProps = {
                ref: index === 0 ? firstInputRef : undefined,
                defaultValue: field.secret ? '' : (defaultValues[field.name] ?? ''),
                inputMode: field.inputMode,
                maxLength: field.maxLength,
                pattern: field.pattern ?? (required ? String.raw`.*\S.*` : undefined),
                placeholder: keepsSavedSecret
                  ? t(($) => $['tracing.configProvider.configuredSecretPlaceholder'], {
                      ns: 'app',
                    })
                  : (field.placeholder ??
                    t(($) => $['tracing.configProvider.placeholder'], {
                      ns: 'app',
                      key: labelText,
                    })),
                required,
                onValueChange:
                  field.destination && onDestinationChange
                    ? (value: string) => onDestinationChange(field.name, value)
                    : undefined,
              }
              return (
                <Field key={field.name} name={field.name} disabled={pending}>
                  <FieldLabel>
                    {labelText}
                    {required && (
                      <span aria-hidden className="text-text-destructive">
                        *
                      </span>
                    )}
                  </FieldLabel>
                  {maskSecrets && field.secret ? (
                    <SecretInput {...inputProps} />
                  ) : (
                    <Input
                      {...inputProps}
                      autoComplete={field.secret ? 'off' : undefined}
                      type={field.type}
                    />
                  )}
                  {description && (
                    <FieldDescription>{t(($) => $[description], { ns: 'app' })}</FieldDescription>
                  )}
                  <FieldError match="valueMissing">
                    {t(($) => $['errorMsg.fieldRequired'], { ns: 'common', field: labelText })}
                  </FieldError>
                  <FieldError match="patternMismatch" />
                  <FieldError match="typeMismatch" />
                </Field>
              )
            })}
            {children}
          </div>
        </DialogBody>
        <DialogFooter>
          <a
            className="me-auto flex items-center gap-1 rounded-sm text-xs leading-4.5 font-normal text-primary-600 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-components-button-primary-bg"
            href={tracingProviders[provider].docUrl}
            rel="noopener noreferrer"
            target="_blank"
          >
            <span>
              {t(($) => $['tracing.configProvider.viewDocsLink'], {
                ns: 'app',
                key: providerTitle,
              })}
            </span>
            <span aria-hidden className="i-custom-vender-line-general-link-external-02 size-3" />
          </a>
          {removal && (
            <>
              <AlertDialog
                onOpenChange={(open, details) => {
                  if (!open && removal.pending) details.cancel()
                }}
                onOpenChangeComplete={(open) => {
                  if (!open) removal.onDismiss?.()
                }}
              >
                <AlertDialogTrigger render={<Button tone="destructive" disabled={pending} />}>
                  {t(($) => $['operation.remove'], { ns: 'common' })}
                </AlertDialogTrigger>
                <AlertDialogContent backdropProps={{ forceRender: true }}>
                  <AlertDialogHeader>
                    <AlertDialogTitle>
                      {t(($) => $['tracing.configProvider.removeConfirmTitle'], {
                        ns: 'app',
                        key: providerTitle,
                      })}
                    </AlertDialogTitle>
                    <AlertDialogDescription>
                      {t(
                        ($) =>
                          $[
                            `tracing.configProvider.${removal.inUse ? 'removeConfirmContentInUse' : 'removeConfirmContentNotInUse'}`
                          ],
                        { ns: 'app', key: providerTitle },
                      )}
                    </AlertDialogDescription>
                  </AlertDialogHeader>
                  {removal.error && (
                    <p role="alert" className="px-6 system-sm-regular text-text-destructive">
                      {removal.error}
                    </p>
                  )}
                  <AlertDialogFooter>
                    <AlertDialogCancelButton disabled={removal.pending}>
                      {t(($) => $['operation.cancel'], { ns: 'common' })}
                    </AlertDialogCancelButton>
                    <AlertDialogConfirmButton onClick={removal.onConfirm} loading={removal.pending}>
                      {t(($) => $['operation.remove'], { ns: 'common' })}
                    </AlertDialogConfirmButton>
                  </AlertDialogFooter>
                </AlertDialogContent>
              </AlertDialog>
              <Separator orientation="vertical" className="mx-1 h-4.5" />
            </>
          )}
          <DialogClose disabled={pending} render={<Button variant="secondary" />}>
            {t(($) => $['operation.cancel'], { ns: 'common' })}
          </DialogClose>
          <Button type="submit" variant="primary" loading={pending}>
            {t(($) => $[`operation.${removal ? 'save' : 'saveAndEnable'}`], { ns: 'common' })}
          </Button>
        </DialogFooter>
        {footer}
      </Form>
    </>
  )
}
