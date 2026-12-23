'use client'

import type { ExternalTracingConfigurationResponse } from '@dify/contracts/api/console/external-agents/types.gen'
import type { ConfigurableTracingProvider } from './providers'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { Popover, PopoverContent } from '@langgenius/dify-ui/popover'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { TracingConfigPanel, TracingProviderGroups } from './config-panel'
import { TracingConfigTrigger } from './config-trigger'
import { ProviderConfigurationDialog } from './external-agent-provider-dialog'
import { TracingProviderCard } from './provider-panel'
import { configurableProviders, tracingProviders } from './providers'

type ExternalAgentTracingConfigurationProps = {
  agentId: string
  readOnly: boolean
}

function ExternalAgentTracingConfigurationSession({
  agentId,
  readOnly,
}: ExternalAgentTracingConfigurationProps) {
  const { t } = useTranslation(['app', 'common', 'agentRoster'])
  const queryClient = useQueryClient()
  const overview = useQuery(
    consoleQuery.externalAgents.byAgentId.tracingConfig.get.queryOptions({
      input: readOnly ? skipToken : { params: { agent_id: agentId } },
      retry: false,
    }),
  )
  const save = useMutation(
    consoleQuery.externalAgents.byAgentId.tracingConfig.byProvider.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const remove = useMutation(
    consoleQuery.externalAgents.byAgentId.tracingConfig.byProvider.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const [editor] = useState(() =>
    createDialogHandle<{
      config: ExternalTracingConfigurationResponse | undefined
      inUse: boolean
      provider: ConfigurableTracingProvider
    }>(),
  )
  const configs = new Map(overview.data?.providers.map((config) => [config.provider, config]))
  const configuredProviders = configurableProviders.filter((provider) => configs.has(provider))
  const selectedProvider =
    configuredProviders.find((provider) => provider === overview.data?.enabled_provider) ??
    configuredProviders[0] ??
    null
  const enabled = selectedProvider !== null && selectedProvider === overview.data?.enabled_provider
  const availableProviders = configurableProviders.filter((provider) => !configs.has(provider))
  const closeEditor = () => editor.close()
  const setProvider = useMutation(
    consoleQuery.externalAgents.byAgentId.tracingConfig.byProvider.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const readEditor = useMutation({
    mutationFn: ({ provider }: { provider: ConfigurableTracingProvider; refresh: boolean }) =>
      readProviderConfig(provider),
    meta: { errorToast: false },
  })
  const update = useMutation({
    mutationFn: async ({
      provider,
      enabled,
    }: {
      provider: ConfigurableTracingProvider
      enabled: boolean
    }) => {
      const state = configs.get(provider)
      if (!state) return
      // Status writes use the revision displayed to the owner. Read only the chosen provider's public values.
      const { configuration } = await readProviderConfig(provider)
      if (!configuration) {
        await overview.refetch()
        return
      }
      const values = Object.fromEntries(
        tracingProviders[provider].fields
          .filter((field) => !field.secret && configuration.values[field.name] !== undefined)
          .map((field) => [field.name, configuration.values[field.name]]),
      )
      await setProvider.mutateAsync({
        params: { agent_id: agentId, provider },
        body: {
          config: values,
          enabled,
          capture_content: state.capture_content,
          expected_revision: state.revision,
        },
      })
    },
    meta: { errorToast: false },
  })
  const isWriting = update.isPending || readEditor.isPending || save.isPending || remove.isPending
  const cannotEnable = isWriting || !selectedProvider
  const popupError = update.error ?? (!readEditor.variables?.refresh ? readEditor.error : null)
  const editorError = (readEditor.variables?.refresh ? readEditor.error : null) ?? save.error
  const errorMessage = (error: unknown) =>
    error
      ? (getErrorMessage(error) ?? t(($) => $['external.api.saveFailed'], { ns: 'agentRoster' }))
      : undefined

  function readProviderConfig(provider: ConfigurableTracingProvider) {
    return queryClient.query(
      consoleQuery.externalAgents.byAgentId.tracingConfig.byProvider.get.queryOptions({
        input: { params: { agent_id: agentId, provider } },
        meta: { errorToast: false },
        staleTime: 0,
        retry: false,
      }),
    )
  }

  function updateConfiguration(changes: {
    enabled: boolean
    provider?: ConfigurableTracingProvider
  }) {
    const provider = changes.provider ?? selectedProvider
    if (!provider || !configs.has(provider) || isWriting) return
    readEditor.reset()
    update.mutate({ provider, enabled: changes.enabled })
  }

  function openEditor(provider: ConfigurableTracingProvider) {
    if (isWriting || editor.isOpen) return
    save.reset()
    remove.reset()
    update.reset()
    readEditor.mutate(
      { provider, refresh: false },
      {
        onSuccess: (response) => {
          editor.openWithPayload({
            config: response.configuration ?? undefined,
            inUse: enabled && provider === selectedProvider,
            provider,
          })
        },
      },
    )
  }

  function saveProviderConfig(
    provider: ConfigurableTracingProvider,
    values: Record<string, string>,
    captureContent: boolean,
    config: ExternalTracingConfigurationResponse | undefined,
  ) {
    if (isWriting) return
    save.mutate(
      {
        params: { agent_id: agentId, provider },
        body: {
          config: values,
          enabled: config?.enabled ?? true,
          capture_content: captureContent,
          expected_revision: config?.revision ?? 0,
        },
      },
      { onSuccess: closeEditor },
    )
  }
  function removeProviderConfig(provider: ConfigurableTracingProvider, revision: number) {
    if (isWriting) return
    remove.mutate(
      {
        params: { agent_id: agentId, provider },
        query: { expected_revision: revision },
      },
      { onSuccess: closeEditor },
    )
  }
  function refreshEditor(payload: { provider: ConfigurableTracingProvider; inUse: boolean }) {
    if (!editor.isOpen || isWriting) return
    readEditor.mutate(
      { provider: payload.provider, refresh: true },
      {
        onSuccess: (response) => {
          if (!editor.isOpen) return
          save.reset()
          remove.reset()
          editor.openWithPayload({ ...payload, config: response.configuration ?? undefined })
        },
      },
    )
  }

  if (readOnly) return null
  if (!overview.data && overview.isError)
    return (
      <div className="flex items-center gap-2">
        <p role="alert" className="system-xs-regular text-text-destructive">
          {t(($) => $['tracing.inherited.loadFailed'], { ns: 'app' })}
        </p>
        <Button size="sm" loading={overview.isFetching} onClick={() => void overview.refetch()}>
          {t(($) => $['operation.retry'], { ns: 'common' })}
        </Button>
      </div>
    )
  if (overview.isPending)
    return <Button loading>{t(($) => $['tracing.title'], { ns: 'app' })}</Button>

  return (
    <Popover>
      <TracingConfigTrigger
        configured={selectedProvider !== null}
        enabled={enabled}
        provider={selectedProvider}
      />
      <PopoverContent
        align="end"
        sideOffset={12}
        className="border-none bg-transparent p-0 shadow-none"
      >
        <TracingConfigPanel
          enabled={enabled}
          disabled={cannotEnable}
          switchDescription={
            cannotEnable ? t(($) => $['tracing.disabledTip'], { ns: 'app' }) : undefined
          }
          onEnabledChange={(enabled) => updateConfiguration({ enabled })}
        >
          {popupError && (
            <p role="alert" className="mt-2 system-xs-regular text-text-destructive">
              {errorMessage(popupError)}
            </p>
          )}
          <Separator className="my-3 bg-divider-subtle" />
          <RadioGroup<ConfigurableTracingProvider | null>
            aria-label={t(($) => $['tracing.configProviderTitle.configured'], { ns: 'app' })}
            className="block space-y-2"
            value={selectedProvider}
            disabled={isWriting}
            onValueChange={(provider) => {
              if (provider && configs.has(provider))
                updateConfiguration({ enabled: true, provider })
            }}
          >
            <TracingProviderGroups
              configured={configuredProviders}
              available={availableProviders}
              renderProvider={(provider) => (
                <TracingProviderCard
                  provider={provider}
                  selectable={configs.has(provider)}
                  selected={enabled && provider === selectedProvider}
                  actions={
                    <Button
                      className="relative"
                      size="sm"
                      disabled={isWriting}
                      onClick={() => openEditor(provider)}
                    >
                      <span aria-hidden className="i-ri-equalizer-2-line size-3.5" />
                      {t(($) => $['tracing.config'], { ns: 'app' })}
                    </Button>
                  }
                />
              )}
            />
          </RadioGroup>
        </TracingConfigPanel>
      </PopoverContent>
      <Dialog
        handle={editor}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isWriting && details.reason !== 'imperative-action') details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) {
            save.reset()
            remove.reset()
            readEditor.reset()
          }
        }}
      >
        {({ payload }) =>
          payload && (
            <DialogContent className="w-160">
              <ProviderConfigurationDialog
                key={`${payload.provider}:${payload.config?.revision ?? 'new'}`}
                config={payload.config}
                inUse={payload.inUse}
                provider={payload.provider}
                onRemove={() => {
                  if (payload.config)
                    removeProviderConfig(payload.provider, payload.config.revision)
                }}
                onSave={(values, captureContent) =>
                  saveProviderConfig(payload.provider, values, captureContent, payload.config)
                }
                pending={isWriting}
                removing={remove.isPending}
                error={errorMessage(editorError ?? remove.error)}
                removeError={errorMessage(remove.error)}
                onRefresh={() => refreshEditor(payload)}
              />
            </DialogContent>
          )
        }
      </Dialog>
    </Popover>
  )
}

export function ExternalAgentTracingConfiguration(props: ExternalAgentTracingConfigurationProps) {
  return <ExternalAgentTracingConfigurationSession key={props.agentId} {...props} />
}
