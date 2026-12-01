'use client'
import type {
  AppTracePayload,
  AppTraceResponse,
  TraceAppConfigResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { ProviderConfigError } from './provider-panel'
import type { ConfigurableTracingProvider } from './providers'
import type { NativeTracingResource } from './resource'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { PopoverDescription } from '@langgenius/dify-ui/popover'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { useIsMutating, useSuspenseQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { TracingConfigPanel, TracingProviderGroups } from './config-panel'
import { ProviderConfigModal } from './provider-config-modal'
import { ProviderPanel } from './provider-panel'
import { configurableProviders, hasProviderForm } from './providers'
import { usesAgentTracePipeline } from './resource'
import { AppContentAuthorization, TracePolicy } from './trace-policy'

type ConfigPopupProps = {
  resource: NativeTracingResource
  configErrors?: Partial<Record<ConfigurableTracingProvider, ProviderConfigError>>
  readOnly: boolean
  pending: boolean
  policyError?: string
  policy?: AppTraceResponse
  onPolicyChange: (changes: Partial<AppTracePayload>) => Promise<void>
  configs: Partial<Record<ConfigurableTracingProvider, TraceAppConfigResponse | null>>
}

export function ConfigPopup({
  resource,
  configErrors,
  readOnly,
  pending,
  policyError,
  policy,
  onPolicyChange,
  configs,
}: ConfigPopupProps) {
  const { t } = useTranslation(['app'])
  const dialogActionsRef = useRef<DialogActions>(null)
  const firstInputRef = useRef<HTMLInputElement>(null)
  const enabled = policy?.enabled ?? false
  const chosenProvider = hasProviderForm(policy?.tracing_provider) ? policy.tracing_provider : null
  const cannotEnable = !readOnly && !enabled && (!chosenProvider || !configs[chosenProvider])
  const switchDescription = readOnly
    ? t(($) => $['tracing.readOnly'])
    : cannotEnable
      ? t(($) => $['tracing.disabledTip'])
      : undefined
  const chooseProvider = (provider: ConfigurableTracingProvider) =>
    onPolicyChange({ tracing_provider: provider, enabled: true })
  const closeConfig = () => dialogActionsRef.current?.close()
  const isConfigMutating =
    useIsMutating({
      mutationKey:
        resource.kind === 'agent'
          ? consoleQuery.agent.byAgentId.traceConfig.key({ type: 'mutation' })
          : consoleQuery.apps.byAppId.traceConfig.key({ type: 'mutation' }),
    }) > 0
  const { data: agentTracingEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (features) => features.agent_tracing_api_collection_enabled,
  })
  // Deployment availability is independent of the application destination.
  const agentTracingSection = usesAgentTracePipeline(resource)
    ? agentTracingEnabled
      ? chosenProvider
        ? 'settings'
        : null
      : 'unavailable'
    : null
  const groups = [
    configurableProviders.filter((provider) => !!configs[provider]),
    configurableProviders.filter((provider) => !configs[provider]),
  ] as const
  return (
    <Dialog<ConfigurableTracingProvider>
      actionsRef={dialogActionsRef}
      disablePointerDismissal
      onOpenChange={(open, details) => {
        // A closed dialog could not show a failed save or removal; success closes it imperatively.
        if (!open && isConfigMutating && details.reason !== 'imperative-action') details.cancel()
      }}
    >
      {({ payload: provider }) => (
        <>
          <TracingConfigPanel
            enabled={enabled}
            readOnly={readOnly}
            disabled={cannotEnable}
            switchDescription={switchDescription}
            onEnabledChange={(enabled) => {
              void onPolicyChange({ enabled }).catch(() => {})
            }}
          >
            <PopoverDescription className="mt-2 system-xs-regular text-text-tertiary">
              {t(($) => $['tracing.tracingDescription'])}
            </PopoverDescription>
            {policyError && (
              <p role="alert" className="mt-2 system-sm-regular text-text-destructive">
                {policyError}
              </p>
            )}
            {resource.kind === 'app' && usesAgentTracePipeline(resource) && (
              <>
                <Separator className="my-3 bg-divider-subtle" />
                <AppContentAuthorization
                  policy={policy}
                  readOnly={readOnly}
                  onChange={onPolicyChange}
                />
              </>
            )}
            {agentTracingSection === 'unavailable' ? (
              // This availability gate concerns Native Agent internals, not the App content authorization above.
              <p
                role="note"
                className="my-3 flex gap-1.5 rounded-lg bg-background-section px-2.5 py-2 system-xs-regular text-text-tertiary"
              >
                <span aria-hidden className="mt-px i-ri-information-2-line size-3.5 shrink-0" />
                {t(
                  ($) =>
                    $[
                      resource.kind === 'app'
                        ? 'tracing.appAgentTracingUnavailable'
                        : 'tracing.agentTracingUnavailable'
                    ],
                )}
              </p>
            ) : (
              <>
                {agentTracingSection === 'settings' && (
                  <>
                    <Separator className="my-3 bg-divider-subtle" />
                    <TracePolicy
                      resourceKind={resource.kind}
                      policy={policy}
                      readOnly={readOnly}
                      onChange={onPolicyChange}
                    />
                  </>
                )}
                <Separator className="my-3 bg-divider-subtle" />
              </>
            )}
            {readOnly ? (
              chosenProvider ? (
                <ProviderPanel
                  resource={resource}
                  type={chosenProvider}
                  readOnly
                  pending={pending}
                  config={configs[chosenProvider]}
                  isChosen
                />
              ) : (
                <p className="system-sm-regular text-text-secondary">
                  {t(($) => $['tracing.configProviderTitle.notConfigured'])}
                </p>
              )
            ) : (
              <RadioGroup<ConfigurableTracingProvider | null>
                value={chosenProvider}
                readOnly={pending}
                aria-label={t(($) => $['tracing.configProviderTitle.configured'])}
                className="block space-y-2"
                onValueChange={(provider) => {
                  if (provider) void chooseProvider(provider).catch(() => {})
                }}
              >
                <TracingProviderGroups
                  configured={groups[0]}
                  available={groups[1]}
                  renderProvider={(item) => (
                    <ProviderPanel
                      resource={resource}
                      type={item}
                      readOnly={readOnly}
                      pending={pending}
                      config={configs[item]}
                      configError={configErrors?.[item]}
                      isChosen={chosenProvider === item}
                    />
                  )}
                />
              </RadioGroup>
            )}
          </TracingConfigPanel>
          {!readOnly && (
            <DialogContent initialFocus={firstInputRef} className="w-160">
              {provider && (
                <ProviderConfigModal
                  resource={resource}
                  type={provider}
                  config={configs[provider]}
                  inUse={enabled && chosenProvider === provider}
                  firstInputRef={firstInputRef}
                  onSaved={closeConfig}
                  onRemoved={closeConfig}
                />
              )}
            </DialogContent>
          )}
        </>
      )}
    </Dialog>
  )
}
