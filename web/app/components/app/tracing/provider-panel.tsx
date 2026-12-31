import type { TraceAppConfigResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { ConfigurableTracingProvider } from './providers'
import type { NativeTracingResource } from './resource'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { RadioItem } from '@langgenius/dify-ui/radio-group'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { ProviderCapabilities } from './provider-capabilities'
import providerIcons from './provider-icons.module.css'
import { tracingProviders } from './providers'
import { usesAgentTracePipeline } from './resource'

const I18N_PREFIX = 'tracing'

export type ProviderConfigError = {
  onRetry: () => void
  isRetrying: boolean
}

type ProviderPanelProps = {
  resource: NativeTracingResource
  type: ConfigurableTracingProvider
  readOnly: boolean
  pending: boolean
  isChosen: boolean
  config: TraceAppConfigResponse | null | undefined
  configError?: ProviderConfigError
}

export function ProviderPanel({
  resource,
  type,
  readOnly,
  pending,
  isChosen,
  config,
  configError,
}: ProviderPanelProps) {
  const { t } = useTranslation(['app', 'common'])
  const { data: agentTracingEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (features) => features.agent_tracing_api_collection_enabled,
  })
  const hasConfigured = !!config
  const projectUrl = config?.tracing_config?.project_url

  return (
    <TracingProviderCard
      provider={type}
      selected={isChosen}
      selectable={hasConfigured && !configError && !readOnly}
      actions={
        configError ? (
          <Button size="sm" disabled={configError.isRetrying} onClick={configError.onRetry}>
            {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
          </Button>
        ) : (
          !readOnly && (
            <div className="relative flex items-center justify-between space-x-1">
              {hasConfigured && (
                <a
                  className={buttonVariants({ size: 'sm' })}
                  href={projectUrl || undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                  role={projectUrl ? undefined : 'link'}
                  aria-disabled={!projectUrl}
                >
                  <span aria-hidden className="i-custom-vender-solid-general-eye size-3" />
                  {t(($) => $[`${I18N_PREFIX}.view`], { ns: 'app' })}
                </a>
              )}
              <DialogTrigger payload={type} render={<Button size="sm" disabled={pending} />}>
                <span aria-hidden className="i-ri-equalizer-2-line size-3.5" />
                {t(($) => $[`${I18N_PREFIX}.config`], { ns: 'app' })}
              </DialogTrigger>
            </div>
          )
        )
      }
    >
      {isChosen && usesAgentTracePipeline(resource) && agentTracingEnabled && (
        // Sits above the card-wide selection button, like the card actions.
        <div className="relative">
          <ProviderCapabilities resource={resource} provider={type} />
        </div>
      )}
    </TracingProviderCard>
  )
}

export function TracingProviderCard({
  provider,
  selected,
  selectable,
  actions,
  children,
}: {
  provider: ConfigurableTracingProvider
  selected: boolean
  selectable: boolean
  actions: ReactNode
  children?: ReactNode
}) {
  const { t } = useTranslation(['app'])
  const title = t(($) => $[`tracing.${provider}.title`])
  return (
    <div
      className={cn(
        'relative rounded-xl border-[1.5px] bg-background-section-burn px-4 py-3',
        selected
          ? 'border-components-option-card-option-selected-border bg-background-section'
          : 'border-transparent',
      )}
      role="group"
      aria-label={title}
    >
      {selectable && (
        <RadioItem<ConfigurableTracingProvider>
          nativeButton
          value={provider}
          aria-label={title}
          render={<Button variant="ghost" />}
          className="absolute inset-0 h-auto w-full rounded-xl p-0 hover:bg-transparent"
        />
      )}
      <div className="flex items-center justify-between space-x-1">
        <div className="flex items-center">
          <span
            aria-hidden
            className={cn(
              providerIcons[`${provider}Big`],
              tracingProviders[provider].panelIconWidth,
              'h-6',
            )}
          />
          {selected && (
            <Badge tone="accent" className="ms-1">
              {t(($) => $['tracing.inUse'])}
            </Badge>
          )}
        </div>
        {actions}
      </div>
      <div className="mt-2 system-xs-regular text-text-tertiary">
        {t(($) => $[`tracing.${provider}.description`])}
      </div>
      {children}
    </div>
  )
}
