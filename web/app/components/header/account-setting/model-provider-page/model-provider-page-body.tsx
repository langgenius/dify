import type {
  ModelProviderPluginSummaryResponse,
  ModelProviderSummaryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { keepPreviousData, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { Trans, useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useMarketplace } from '@/features/marketplace/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import InstallFromMarketplace from './install-from-marketplace'
import ProviderAddedCard from './provider-added-card'
import QuotaPanel from './provider-added-card/quota-panel'
import SystemQuotaCard from './provider-added-card/system-quota-card'
import { useTrialCredits } from './provider-added-card/use-trial-credits'

export type ModelProviderPluginSummary = ModelProviderPluginSummaryResponse & {
  latestVersion?: string
  latestUniqueIdentifier?: string
}

const FIXED_PROVIDERS = ['langgenius/openai/openai', 'langgenius/anthropic/anthropic']

const getFixedRank = ({ provider }: ModelProviderSummaryResponse) => {
  const index = FIXED_PROVIDERS.indexOf(provider)
  return index === -1 ? FIXED_PROVIDERS.length : index
}

const matchesSearch = ({ provider, label }: ModelProviderSummaryResponse, search: string) =>
  [provider, ...Object.values(label)].some((text) => text?.toLowerCase().includes(search))

function ModelProviderCardSkeleton() {
  return (
    <div className="rounded-xl border-[0.5px] border-divider-regular bg-third-party-model-bg-default shadow-xs">
      <div className="flex py-2 ps-3 pe-2">
        <div className="grow px-1 pt-1 pb-0.5">
          <div className="mb-2 flex h-6 items-center gap-2">
            <Skeleton className="size-6 rounded-md" />
            <Skeleton className="h-4 w-28" />
          </div>
          <div className="flex gap-0.5">
            <Skeleton className="h-4.5 w-8 rounded-[5px]" />
            <Skeleton className="h-4.5 w-24 rounded-[5px]" />
          </div>
        </div>
        <SystemQuotaCard>
          <SystemQuotaCard.Label>
            <SkeletonText className="w-16 system-xs-medium" />
          </SystemQuotaCard.Label>
          <Skeleton className="h-6 rounded-md" />
        </SystemQuotaCard>
      </div>
      <div className="flex h-9.25 items-center justify-between border-t border-t-divider-subtle ps-3 pe-2.75">
        <SkeletonText className="w-16 system-xs-medium" />
        <SkeletonText className="w-32 system-xs-medium" />
      </div>
    </div>
  )
}

function ModelProviderListSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="flex flex-col gap-2"
    >
      {Array.from({ length: 3 }, (_, index) => (
        <ModelProviderCardSkeleton key={index} />
      ))}
    </div>
  )
}

function EmptyProviderState({
  enableMarketplace,
  stepByStepTourTarget,
}: {
  enableMarketplace: boolean
  stepByStepTourTarget?: string
}) {
  const { t } = useTranslation(['plugin', 'modelProvider', 'navigation'])

  return (
    <div
      className="rounded-[10px] bg-workflow-process-bg p-4"
      data-step-by-step-tour-target={stepByStepTourTarget}
    >
      <div className="flex h-10 w-10 items-center justify-center rounded-[10px] border-[0.5px] border-components-card-border bg-components-card-bg shadow-lg backdrop-blur-sm">
        <span aria-hidden className="i-ri-brain-2-line size-5 text-text-primary" />
      </div>
      <div className="mt-2 system-sm-medium text-text-secondary">
        {t(($) => $['modelProvider.emptyProviderTitle'], { ns: 'modelProvider' })}
      </div>
      <p className="mt-1 system-xs-regular text-text-tertiary">
        {enableMarketplace ? (
          <Trans
            i18nKey={($) => $['modelProvider.emptyProviderTipWithMarketplace']}
            ns="modelProvider"
            components={{
              marketplace: (
                <TextLink
                  href="#model-provider-marketplace"
                  aria-label={t(($) => $['marketplace.difyMarketplace'], { ns: 'plugin' })}
                  className="system-xs-medium"
                >
                  {t(($) => $['mainNav.marketplace'], { ns: 'navigation' })}
                </TextLink>
              ),
            }}
          />
        ) : (
          t(($) => $['modelProvider.emptyProviderTip'], { ns: 'modelProvider' })
        )}
      </p>
    </div>
  )
}

type ProviderCardListProps = {
  firstCardTarget?: string
  providers: ModelProviderSummaryResponse[]
  pluginSummaryMap: Map<string, ModelProviderPluginSummary>
  notConfigured?: boolean
}

function isDebuggingProvider(
  provider: ModelProviderSummaryResponse,
  pluginSummaryMap: Map<string, ModelProviderPluginSummary>,
) {
  return pluginSummaryMap.get(provider.plugin_id)?.source === 'remote'
}

function ProviderCardList({
  firstCardTarget,
  providers,
  pluginSummaryMap,
  notConfigured,
}: ProviderCardListProps) {
  const sortedProviders = [...providers].sort((a, b) => {
    const aIsDebuggingPlugin = isDebuggingProvider(a, pluginSummaryMap)
    const bIsDebuggingPlugin = isDebuggingProvider(b, pluginSummaryMap)

    if (aIsDebuggingPlugin === bIsDebuggingPlugin) return 0

    return aIsDebuggingPlugin ? -1 : 1
  })

  return (
    <div className="relative flex flex-col gap-2">
      {sortedProviders.map((provider, index) => {
        const pluginSummary = pluginSummaryMap.get(provider.plugin_id)

        return (
          <div
            key={provider.provider}
            data-step-by-step-tour-target={index === 0 ? firstCardTarget : undefined}
          >
            <ProviderAddedCard
              notConfigured={notConfigured}
              provider={provider}
              pluginSummary={pluginSummary}
            />
          </div>
        )
      })}
    </div>
  )
}

function ProviderLoadError({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation(['common'])

  return (
    <div className="flex flex-col items-center gap-2 py-4">
      <span className="system-sm-regular text-text-tertiary" role="alert">
        {t(($) => $['errorBoundary.title'], { ns: 'common' })}
      </span>
      <Button onClick={onRetry}>{t(($) => $['operation.retry'], { ns: 'common' })}</Button>
    </div>
  )
}

export function ModelProviderPageBody({
  searchText,
  onViewUsage,
}: {
  searchText: string
  onViewUsage?: () => void
}) {
  const { t } = useTranslation(['modelProvider'])
  const search = useDebouncedValue(searchText, 500).toLowerCase()
  const marketplace = useMarketplace()
  const { data: isCloud } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  const summaryQuery = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions(),
  )
  // Which providers can use credits, and how many are left, decides what each card says.
  const trialModelsQuery = useQuery(consoleQuery.trialModels.get.queryOptions({ enabled: isCloud }))
  const { isLoading: isTrialCreditsLoading } = useTrialCredits()
  const failedQueries = [summaryQuery, trialModelsQuery].filter((query) => query.isLoadingError)
  const isLoading = summaryQuery.isLoading || trialModelsQuery.isLoading || isTrialCreditsLoading
  const isReady = !isLoading && failedQueries.length === 0

  const providers = summaryQuery.data?.data ?? []
  const plugins = Object.values(summaryQuery.data?.plugins ?? {})
  const marketplacePluginIds = plugins
    .filter((plugin) => plugin.source === 'marketplace')
    .map((plugin) => plugin.plugin_id)
  const { data: latestVersionData } = useQuery(
    consoleQuery.workspaces.current.plugin.list.latestVersions.post.queryOptions({
      input: { body: { plugin_ids: marketplacePluginIds } },
      enabled: !!marketplacePluginIds.length,
      placeholderData: keepPreviousData,
    }),
  )
  const pluginSummaryMap = new Map<string, ModelProviderPluginSummary>(
    plugins.map((plugin) => {
      const latestVersion = latestVersionData?.versions[plugin.plugin_id]
      return [
        plugin.plugin_id,
        {
          ...plugin,
          latestVersion: latestVersion?.version,
          latestUniqueIdentifier: latestVersion?.unique_identifier,
        },
      ]
    }),
  )

  const hasConfiguredProvider = providers.some((provider) => provider.is_configured)
  const foundProviders = providers.filter((provider) => matchesSearch(provider, search))
  const configuredProviders = foundProviders
    .filter((provider) => provider.is_configured)
    .sort((a, b) => getFixedRank(a) - getFixedRank(b))
  const notConfiguredProviders = foundProviders.filter((provider) => !provider.is_configured)

  return (
    <div className="flex flex-col gap-2">
      {isCloud && (
        <div
          data-step-by-step-tour-target={STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderCredits}
        >
          <QuotaPanel providers={providers} onViewUsage={onViewUsage} />
        </div>
      )}
      {isLoading && <ModelProviderListSkeleton />}
      {!isLoading && failedQueries.length > 0 && (
        <ProviderLoadError onRetry={() => failedQueries.forEach((query) => void query.refetch())} />
      )}
      {isReady && !hasConfiguredProvider && (
        <EmptyProviderState
          enableMarketplace={marketplace !== null}
          stepByStepTourTarget={
            foundProviders.length === 0
              ? STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderProduction
              : undefined
          }
        />
      )}
      {isReady && configuredProviders.length > 0 && (
        <ProviderCardList
          firstCardTarget={STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderProduction}
          providers={configuredProviders}
          pluginSummaryMap={pluginSummaryMap}
        />
      )}
      {isReady && notConfiguredProviders.length > 0 && (
        <div className="flex flex-col gap-2 pt-2">
          <div className="flex h-5 items-center system-md-semibold text-text-primary">
            {t(($) => $['modelProvider.toBeConfigured'], { ns: 'modelProvider' })}
          </div>
          <ProviderCardList
            firstCardTarget={
              configuredProviders.length === 0
                ? STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderProduction
                : undefined
            }
            providers={notConfiguredProviders}
            notConfigured
            pluginSummaryMap={pluginSummaryMap}
          />
        </div>
      )}
      {!isLoading && marketplace && (
        <InstallFromMarketplace
          marketplace={marketplace}
          searchText={searchText}
          stepByStepTourTarget={STEP_BY_STEP_TOUR_TARGETS.integrationModelProviderInstall}
        />
      )}
    </div>
  )
}
