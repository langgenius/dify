'use client'
import type { AppTracePayload } from '@dify/contracts/api/console/apps/types.gen'
import type { ProviderConfigError } from './provider-panel'
import type { ConfigurableTracingProvider } from './providers'
import type { NativeTracingResource, TracingResource } from './resource'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent } from '@langgenius/dify-ui/popover'
import {
  noop,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { traceCapabilitiesQueryOptions } from './capabilities'
import { ConfigPopup } from './config-popup'
import { TracingConfigTrigger } from './config-trigger'
import { ExternalAgentTracingConfiguration } from './external-agent-configuration'
import { configurableProviders } from './providers'
import { tracingSearchParams } from './query-params'
import { usesAgentTracePipeline } from './resource'

type TracingConfigurationProps = {
  resource: TracingResource
  readOnly: boolean
}

export function TracingConfiguration({ resource, readOnly }: TracingConfigurationProps) {
  if (resource.kind === 'external-agent')
    return <ExternalAgentTracingConfiguration agentId={resource.agentId} readOnly={readOnly} />
  return <NativeTracingConfiguration resource={resource} readOnly={readOnly} />
}

function NativeTracingConfiguration({
  resource,
  readOnly,
}: {
  resource: NativeTracingResource
  readOnly: boolean
}) {
  const { t } = useTranslation(['app', 'common'])
  const [destination, setDestination] = useQueryState('tracing', tracingSearchParams.tracing)
  const statusQuery = useQuery(
    resource.kind === 'agent'
      ? consoleQuery.agent.byAgentId.trace.get.queryOptions({
          input: { params: { agent_id: resource.agentId } },
        })
      : consoleQuery.apps.byAppId.trace.get.queryOptions({
          input: { params: { app_id: resource.appId } },
        }),
  )
  const providers = configurableProviders
  const configQueries = useQueries({
    queries: readOnly
      ? []
      : providers.map((provider) =>
          resource.kind === 'agent'
            ? consoleQuery.agent.byAgentId.traceConfig.get.queryOptions({
                input: {
                  params: { agent_id: resource.agentId },
                  query: { tracing_provider: provider },
                },
              })
            : consoleQuery.apps.byAppId.traceConfig.get.queryOptions({
                input: {
                  params: { app_id: resource.appId },
                  query: { tracing_provider: provider },
                },
              }),
        ),
  })
  const configs = new Map(
    providers.map((provider, index) => {
      const response = configQueries[index]?.data
      return [
        provider,
        response && !response.has_not_configured && response.tracing_config ? response : null,
      ] as const
    }),
  )
  const resourceId = resource.kind === 'agent' ? resource.agentId : resource.appId
  const scope = { id: `tracing:${resource.kind}:${resourceId}` }
  const updateAppTrace = useMutation(
    consoleQuery.apps.byAppId.trace.post.mutationOptions({
      meta: { errorToast: false },
      scope,
    }),
  )
  const updateAgentTrace = useMutation(
    consoleQuery.agent.byAgentId.trace.post.mutationOptions({
      meta: { errorToast: false },
      scope,
    }),
  )
  const updateTracingStatus = resource.kind === 'agent' ? updateAgentTrace : updateAppTrace
  const isCurrentMutation =
    (resource.kind === 'agent'
      ? updateAgentTrace.variables?.params.agent_id
      : updateAppTrace.variables?.params.app_id) === resourceId
  const pending = isCurrentMutation && updateTracingStatus.isPending
  const tracingStatus = pending ? updateTracingStatus.variables.body : statusQuery.data
  const enabled = tracingStatus?.enabled ?? false
  const inUseTracingProvider =
    providers.find((provider) => provider === tracingStatus?.tracing_provider) ?? null
  const queryClient = useQueryClient()
  // The popup's selected provider card shows these; start the request once the user aims at the trigger.
  const { data: agentTracingEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (features) => features.agent_tracing_api_collection_enabled,
  })
  const prefetchCapabilities = () => {
    if (!inUseTracingProvider || !usesAgentTracePipeline(resource) || !agentTracingEnabled) return
    void queryClient
      .query(traceCapabilitiesQueryOptions(resource, inUseTracingProvider))
      .catch(noop)
  }
  const updatePolicy = async (changes: Partial<AppTracePayload>) => {
    if (!tracingStatus || readOnly) return
    const body: AppTracePayload = {
      enabled,
      tracing_provider: tracingStatus.tracing_provider ?? null,
      capture_content: tracingStatus.capture_content ?? false,
      capture_agent: tracingStatus.capture_agent ?? true,
      ...changes,
    }
    if (resource.kind === 'agent')
      await updateAgentTrace.mutateAsync({ params: { agent_id: resource.agentId }, body })
    else await updateAppTrace.mutateAsync({ params: { app_id: resource.appId }, body })
  }
  const hasConfiguredTracing =
    !!inUseTracingProvider || [...configs.values()].some((config) => config !== null)
  const configErrors: Partial<Record<ConfigurableTracingProvider, ProviderConfigError>> = {}
  configQueries.forEach((query, index) => {
    const provider = providers[index]
    if (!readOnly && provider && query.isFetched && !query.data) {
      configErrors[provider] = {
        onRetry: () => {
          void query.refetch()
        },
        isRetrying: query.isFetching,
      }
    }
  })
  const statusFailed = statusQuery.isError && !tracingStatus
  if (statusFailed) {
    return (
      <Button
        variant="secondary"
        disabled={statusQuery.isFetching}
        onClick={() => {
          void statusQuery.refetch()
        }}
      >
        {t(($) => $['tracing.title'], { ns: 'app' })}
        {' · '}
        {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
      </Button>
    )
  }
  const isLoading =
    statusQuery.isPending || configQueries.some((query) => query.isPending && !query.isFetched)

  if (isLoading) {
    return (
      <div role="status" aria-label={t(($) => $['tracing.title'], { ns: 'app' })}>
        <span className="sr-only">{t(($) => $.loading, { ns: 'common' })}</span>
        <SkeletonRectangle aria-hidden="true" className="my-0 h-10 w-56 rounded-xl" />
      </div>
    )
  }

  if (
    resource.kind === 'app' &&
    readOnly &&
    !hasConfiguredTracing &&
    !usesAgentTracePipeline(resource)
  )
    return null

  return (
    <Popover
      key={resource.kind === 'agent' ? resource.agentId : resource.appId}
      open={destination === 'configure'}
      onOpenChange={(open) => {
        void setDestination(open ? 'configure' : null)
      }}
    >
      <TracingConfigTrigger
        configured={hasConfiguredTracing}
        enabled={enabled}
        provider={inUseTracingProvider}
        onAim={prefetchCapabilities}
      />
      <PopoverContent
        align="end"
        sideOffset={12}
        className="border-none bg-transparent shadow-none"
      >
        <ConfigPopup
          resource={resource}
          readOnly={readOnly}
          pending={pending}
          policyError={isCurrentMutation ? getErrorMessage(updateTracingStatus.error) : undefined}
          policy={tracingStatus}
          onPolicyChange={updatePolicy}
          configs={Object.fromEntries(configs)}
          configErrors={configErrors}
        />
      </PopoverContent>
    </Popover>
  )
}
