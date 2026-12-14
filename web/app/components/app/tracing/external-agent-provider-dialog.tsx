'use client'

import type { ExternalTracingConfigurationResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { ConfigurableTracingProvider } from './providers'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ProviderConfigForm } from './provider-config-form'
import { tracingProviders } from './providers'

type ProviderConfigurationDialogProps = {
  config: ExternalTracingConfigurationResponse | undefined
  inUse: boolean
  provider: ConfigurableTracingProvider
  onRemove: () => void
  onSave: (config: Record<string, string>, captureContent: boolean) => void
  pending: boolean
  error?: string
  removing: boolean
  removeError?: string
  onRefresh: () => void
}

export function ProviderConfigurationDialog({
  config,
  inUse,
  provider,
  onRemove,
  onSave,
  pending,
  error,
  removing,
  removeError,
  onRefresh,
}: ProviderConfigurationDialogProps) {
  const { t } = useTranslation(['app', 'common', 'agentRoster'])
  const [captureContent, setCaptureContent] = useState(config?.capture_content ?? false)
  const defaultValues = Object.fromEntries(
    tracingProviders[provider].fields.map((field) => {
      const value = config?.values[field.name]
      return [field.name, typeof value === 'string' ? value : '']
    }),
  )

  return (
    <ProviderConfigForm
      provider={provider}
      defaultValues={defaultValues}
      configuredSecrets={config?.configured_secrets ?? []}
      pending={pending}
      onSave={(values) => onSave(values, captureContent)}
      maskSecrets
      removal={
        config ? { inUse, onConfirm: onRemove, pending: removing, error: removeError } : undefined
      }
    >
      <Field>
        <div className="flex items-center justify-between gap-3">
          <FieldLabel>{t(($) => $['tracing.captureContent'], { ns: 'app' })}</FieldLabel>
          <Switch
            aria-label={t(($) => $['tracing.captureContent'], { ns: 'app' })}
            checked={captureContent}
            onCheckedChange={setCaptureContent}
            disabled={pending}
          />
        </div>
        <FieldDescription>
          {t(($) => $['tracing.captureContentDescription'], { ns: 'app' })}
        </FieldDescription>
      </Field>
      {error && (
        <Alert type="error" role="alert">
          <AlertTitle>{error}</AlertTitle>
          <AlertActions>
            <Button size="small" disabled={pending} onClick={onRefresh}>
              {t(($) => $['external.api.loadLatest'], { ns: 'agentRoster' })}
            </Button>
          </AlertActions>
        </Alert>
      )}
    </ProviderConfigForm>
  )
}
