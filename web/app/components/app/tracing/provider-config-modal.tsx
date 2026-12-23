'use client'
import type {
  TraceAppConfigResponse,
  TraceConfigPayload,
} from '@dify/contracts/api/console/apps/types.gen'
import type { RefObject } from 'react'
import type { ConfigurableTracingProvider, TracingProviderField } from './providers'
import type { NativeTracingResource } from './resource'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EncryptedBottom } from '@/app/components/base/encrypted-bottom'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { ProviderConfigForm } from './provider-config-form'
import { normalizeDestination, tracingProviders } from './providers'

type ProviderConfigModalProps = {
  resource: NativeTracingResource
  type: ConfigurableTracingProvider
  /** The saved configuration; absent while the provider is not configured yet. */
  config: TraceAppConfigResponse | null | undefined
  /** Whether traces currently go to this provider, so removing it turns tracing off. */
  inUse: boolean
  onRemoved: () => void
  firstInputRef: RefObject<HTMLInputElement | null>
  onSaved: () => void
}

export function ProviderConfigModal({
  resource,
  type,
  config,
  inUse,
  onRemoved,
  firstInputRef,
  onSaved,
}: ProviderConfigModalProps) {
  const { t } = useTranslation(['app', 'common', 'modelProvider'])
  const createAppConfig = useMutation(
    consoleQuery.apps.byAppId.traceConfig.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const createAgentConfig = useMutation(
    consoleQuery.agent.byAgentId.traceConfig.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const updateAppConfig = useMutation(
    consoleQuery.apps.byAppId.traceConfig.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const updateAgentConfig = useMutation(
    consoleQuery.agent.byAgentId.traceConfig.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const removeAppConfig = useMutation(
    consoleQuery.apps.byAppId.traceConfig.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const removeAgentConfig = useMutation(
    consoleQuery.agent.byAgentId.traceConfig.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const createConfig = resource.kind === 'agent' ? createAgentConfig : createAppConfig
  const updateConfig = resource.kind === 'agent' ? updateAgentConfig : updateAppConfig
  const removeConfig = resource.kind === 'agent' ? removeAgentConfig : removeAppConfig
  const fields: readonly TracingProviderField[] = tracingProviders[type].fields
  const savedValues = config?.tracing_config
  const configuredSecrets = config?.configured_secrets ?? []
  // Mirrors the destination inputs, which start from the values loaded when the form opened.
  const [destinationDrafts, setDestinationDrafts] = useState(() =>
    Object.fromEntries(
      fields
        .filter((field) => field.destination)
        .map((field) => [field.name, savedValues?.[field.name] ?? '']),
    ),
  )
  const submittedValue = (name: string, value: string) =>
    value === '' && savedValues?.[name] === null ? null : value
  // The API keeps saved secrets only for the destination they were entered for.
  const destinationChanged = fields.some(
    (field) =>
      field.destination &&
      normalizeDestination(
        type,
        submittedValue(field.name, destinationDrafts[field.name] ?? ''),
      ) !== normalizeDestination(type, savedValues?.[field.name] ?? null),
  )
  const isEdit = !!config
  const saveError = createConfig.error ?? updateConfig.error
  const pending = createConfig.isPending || updateConfig.isPending || removeConfig.isPending
  const handleRemove = () => {
    if (pending) return
    const query = { tracing_provider: type }
    if (resource.kind === 'agent')
      removeAgentConfig.mutate(
        { params: { agent_id: resource.agentId }, query },
        { onSuccess: onRemoved },
      )
    else
      removeAppConfig.mutate(
        { params: { app_id: resource.appId }, query },
        { onSuccess: onRemoved },
      )
  }
  const handleSave = (values: TraceConfigPayload['tracing_config']) => {
    if (pending) return
    if (isEdit) createConfig.reset()
    else updateConfig.reset()
    const tracingConfig: TraceConfigPayload['tracing_config'] = {}
    for (const field of fields) {
      const value = values[field.name] ?? ''
      if (field.secret) {
        // A secret left out keeps its saved value, so only a newly entered one is sent.
        if (value !== '') tracingConfig[field.name] = value
        continue
      }
      tracingConfig[field.name] = submittedValue(field.name, value)
    }
    const body: TraceConfigPayload = { tracing_provider: type, tracing_config: tracingConfig }
    if (!isEdit) body.activate = true
    if (resource.kind === 'agent')
      (isEdit ? updateAgentConfig : createAgentConfig).mutate(
        { params: { agent_id: resource.agentId }, body },
        { onSuccess: onSaved },
      )
    else
      (isEdit ? updateAppConfig : createAppConfig).mutate(
        { params: { app_id: resource.appId }, body },
        { onSuccess: onSaved },
      )
  }

  const defaultValues = Object.fromEntries(
    fields.map((field) => [field.name, savedValues?.[field.name] ?? field.defaultValue ?? '']),
  )

  return (
    <ProviderConfigForm
      provider={type}
      defaultValues={defaultValues}
      configuredSecrets={destinationChanged ? [] : configuredSecrets}
      firstInputRef={firstInputRef}
      onDestinationChange={(name, value) =>
        setDestinationDrafts((drafts) => ({ ...drafts, [name]: value }))
      }
      pending={pending}
      onSave={handleSave}
      removal={
        isEdit
          ? {
              inUse,
              onConfirm: handleRemove,
              pending: removeConfig.isPending,
              error: removeConfig.error
                ? (getErrorMessage(removeConfig.error) ??
                  t(($) => $['api.actionFailed'], { ns: 'common' }))
                : undefined,
              onDismiss: removeConfig.reset,
            }
          : undefined
      }
      footer={
        <EncryptedBottom
          front={t(($) => $['modelProvider.encrypted.front'], { ns: 'modelProvider' })}
          back={t(($) => $['modelProvider.encrypted.back'], { ns: 'modelProvider' })}
        />
      }
    >
      {saveError && (
        <p role="alert" className="mt-4 system-sm-regular text-text-destructive">
          {getErrorMessage(saveError) ?? t(($) => $['api.actionFailed'], { ns: 'common' })}
        </p>
      )}
    </ProviderConfigForm>
  )
}
