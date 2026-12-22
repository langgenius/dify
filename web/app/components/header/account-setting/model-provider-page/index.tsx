import type {
  ModelProviderPluginSummaryResponse,
  ModelProviderSummaryListResponse,
  ModelProviderSummaryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import { parseAsStringLiteral, useQueryState } from 'nuqs'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { HostedCreditsLedger } from '@/app/components/billing/hosted-credits/ledger'
import { usePluginSettingsAccess } from '@/app/components/plugins/plugin-page/use-reference-setting'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { useMarketplace } from '@/features/marketplace/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { UpdateSettingDialog } from '../update-setting-dialog'
import { canConfigureModelsAtom } from './atoms'
import { ModelTypeEnum } from './declarations'
import { useDefaultModel } from './hooks'
import ModelProviderPageBody from './model-provider-page-body'
import QuotaPanel from './provider-added-card/quota-panel'
import { useTrialCredits } from './provider-added-card/use-trial-credits'
import { SystemModelTrigger } from './system-model-selector/trigger'

const EMPTY_MODEL_PROVIDERS: ModelProviderSummaryListResponse['data'] = []
const EMPTY_MODEL_PROVIDER_PLUGINS: ModelProviderSummaryListResponse['plugins'] = {}

type SystemModelConfigStatus =
  | 'no-provider'
  | 'none-configured'
  | 'partially-configured'
  | 'fully-configured'

type Props = {
  layout?: (parts: { body: ReactNode; toolbar: ReactNode; heading?: ReactNode }) => ReactNode
  onOpenMarketplace?: () => void
  onSearchTextChange?: (value: string) => void
  searchText: string
  stickyToolbar?: boolean
}

const usageView = parseAsStringLiteral(['usage'] as const)

const FixedModelProvider = ['langgenius/openai/openai', 'langgenius/anthropic/anthropic']

export type ModelProviderPluginSummary = ModelProviderPluginSummaryResponse & {
  latestVersion?: string
  latestUniqueIdentifier?: string
}

const ModelProviderPage = ({
  layout,
  onOpenMarketplace,
  onSearchTextChange,
  searchText,
  stickyToolbar,
}: Props) => {
  const debouncedSearchText = useDebouncedValue(searchText, 500)
  const { t } = useTranslation(['modelProvider', 'billing', 'navigation'])
  const [view, setView] = useQueryState('view', usageView)
  const isManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { canSetPluginPreferences } = usePluginSettingsAccess()
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)
  const defaultModelQueryOptions = { enabled: canConfigureModels }
  const { data: textGenerationDefaultModel, isLoading: isTextGenerationDefaultModelLoading } =
    useDefaultModel(ModelTypeEnum.textGeneration, defaultModelQueryOptions)
  const { data: embeddingsDefaultModel, isLoading: isEmbeddingsDefaultModelLoading } =
    useDefaultModel(ModelTypeEnum.textEmbedding, defaultModelQueryOptions)
  const { data: rerankDefaultModel, isLoading: isRerankDefaultModelLoading } = useDefaultModel(
    ModelTypeEnum.rerank,
    defaultModelQueryOptions,
  )
  const { data: speech2textDefaultModel, isLoading: isSpeech2textDefaultModelLoading } =
    useDefaultModel(ModelTypeEnum.speech2text, defaultModelQueryOptions)
  const { data: ttsDefaultModel, isLoading: isTTSDefaultModelLoading } = useDefaultModel(
    ModelTypeEnum.tts,
    defaultModelQueryOptions,
  )
  const { data: providerSummary, isLoading: isProviderSummaryLoading } = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions(),
  )
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const isCloud = deploymentEdition === 'CLOUD'
  const { isPending: isTrialModelsPending } = useQuery(
    consoleQuery.trialModels.get.queryOptions({ enabled: isCloud }),
  )
  const { isLoading: isTrialCreditsLoading, meteredBalance } = useTrialCredits()
  const canViewUsage = isCloud && isManager && !!meteredBalance
  const isLoadingModelProviders =
    isProviderSummaryLoading || (isCloud && (isTrialModelsPending || isTrialCreditsLoading))
  const providers = providerSummary?.data ?? EMPTY_MODEL_PROVIDERS
  const modelProviderPlugins = providerSummary?.plugins ?? EMPTY_MODEL_PROVIDER_PLUGINS

  const marketplacePluginIds = useMemo(
    () =>
      Object.values(modelProviderPlugins)
        .filter((plugin) => plugin.source === 'marketplace')
        .map((plugin) => plugin.plugin_id),
    [modelProviderPlugins],
  )
  const { data: latestVersionData } = useQuery(
    consoleQuery.workspaces.current.plugin.list.latestVersions.post.queryOptions({
      input: { body: { plugin_ids: marketplacePluginIds } },
      enabled: !!marketplacePluginIds.length,
    }),
  )
  const pluginSummaryMap = useMemo(() => {
    const map = new Map<string, ModelProviderPluginSummary>()
    for (const plugin of Object.values(modelProviderPlugins)) {
      const latestVersion = latestVersionData?.versions[plugin.plugin_id]
      map.set(plugin.plugin_id, {
        ...plugin,
        latestVersion: latestVersion?.version,
        latestUniqueIdentifier: latestVersion?.unique_identifier,
      })
    }
    return map
  }, [latestVersionData, modelProviderPlugins])
  const marketplace = useMarketplace()
  const isDefaultModelLoading =
    isTextGenerationDefaultModelLoading ||
    isEmbeddingsDefaultModelLoading ||
    isRerankDefaultModelLoading ||
    isSpeech2textDefaultModelLoading ||
    isTTSDefaultModelLoading
  const [configuredProviders, notConfiguredProviders] = useMemo(() => {
    const configuredProviders: ModelProviderSummaryResponse[] = []
    const notConfiguredProviders: ModelProviderSummaryResponse[] = []

    providers.forEach((provider) => {
      if (provider.is_configured) {
        configuredProviders.push(provider)
      } else {
        notConfiguredProviders.push(provider)
      }
    })

    configuredProviders.sort((a, b) => {
      if (FixedModelProvider.includes(a.provider) && FixedModelProvider.includes(b.provider))
        return FixedModelProvider.indexOf(a.provider) - FixedModelProvider.indexOf(b.provider) > 0
          ? 1
          : -1
      else if (FixedModelProvider.includes(a.provider)) return -1
      else if (FixedModelProvider.includes(b.provider)) return 1
      return 0
    })

    return [configuredProviders, notConfiguredProviders]
  }, [providers])

  const systemModelConfigStatus: SystemModelConfigStatus = useMemo(() => {
    const defaultModels = [
      textGenerationDefaultModel,
      embeddingsDefaultModel,
      rerankDefaultModel,
      speech2textDefaultModel,
      ttsDefaultModel,
    ]
    const configuredCount = defaultModels.filter(Boolean).length
    if (configuredCount === 0 && configuredProviders.length === 0) return 'no-provider'
    if (configuredCount === 0) return 'none-configured'
    if (configuredCount < defaultModels.length) return 'partially-configured'
    return 'fully-configured'
  }, [
    configuredProviders,
    textGenerationDefaultModel,
    embeddingsDefaultModel,
    rerankDefaultModel,
    speech2textDefaultModel,
    ttsDefaultModel,
  ])
  const warningTextKey =
    systemModelConfigStatus === 'no-provider' || systemModelConfigStatus === 'none-configured'
      ? 'modelProvider.noneConfigured'
      : null
  const showWarning =
    canConfigureModels && !isLoadingModelProviders && !isDefaultModelLoading && !!warningTextKey
  const systemModelSelector = (className: string) => {
    if (!canConfigureModels) return null

    return (
      <SystemModelTrigger
        className={className}
        notConfigured={showWarning}
        isLoading={isDefaultModelLoading}
      />
    )
  }

  const [filteredConfiguredProviders, filteredNotConfiguredProviders] = useMemo(() => {
    const filteredConfiguredProviders = configuredProviders.filter(
      (provider) =>
        provider.provider.toLowerCase().includes(debouncedSearchText.toLowerCase()) ||
        Object.values(provider.label).some((text) =>
          text?.toLowerCase().includes(debouncedSearchText.toLowerCase()),
        ),
    )
    const filteredNotConfiguredProviders = notConfiguredProviders.filter(
      (provider) =>
        provider.provider.toLowerCase().includes(debouncedSearchText.toLowerCase()) ||
        Object.values(provider.label).some((text) =>
          text?.toLowerCase().includes(debouncedSearchText.toLowerCase()),
        ),
    )

    return [filteredConfiguredProviders, filteredNotConfiguredProviders]
  }, [configuredProviders, debouncedSearchText, notConfiguredProviders])
  const showEmptyProvider = !isLoadingModelProviders && !configuredProviders.length
  const showConfiguredProviders = !isLoadingModelProviders && !!filteredConfiguredProviders?.length
  const showNotConfiguredProviders =
    !isLoadingModelProviders && !!filteredNotConfiguredProviders?.length
  const toolbar = (
    <div
      className={
        stickyToolbar
          ? layout
            ? 'flex w-full items-center justify-between gap-3'
            : 'sticky top-0 z-10 -mx-6 mb-2 flex items-center justify-between gap-3 bg-components-panel-bg px-6 pb-2'
          : 'mb-2 flex items-center justify-between gap-3'
      }
    >
      <SearchInput
        className="w-50 shrink-0"
        placeholder={t(($) => $['modelProvider.searchModels'], { ns: 'modelProvider' })}
        value={searchText}
        onValueChange={onSearchTextChange ?? noop}
      />
      <div className="flex shrink-0 items-center justify-end gap-2">
        <div
          className={
            showWarning
              ? 'relative inline-flex shrink-0 items-center gap-2 overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur py-1 ps-2.5 pe-1 shadow-xs backdrop-blur-[5px]'
              : 'contents'
          }
        >
          {showWarning && (
            <>
              <div className="pointer-events-none absolute -inset-px bg-[linear-gradient(119deg,rgba(247,144,9,0.25)_0%,rgba(255,255,255,0)_100%)] opacity-40" />
              <div className="relative flex shrink-0 items-center gap-1">
                <span
                  aria-hidden
                  className="i-ri-alert-fill size-4 shrink-0 text-text-warning-secondary"
                />
                <span
                  className="shrink-0 system-sm-medium whitespace-nowrap text-text-primary"
                  title={t(($) => $[warningTextKey], { ns: 'modelProvider' })}
                >
                  {t(($) => $[warningTextKey], { ns: 'modelProvider' })}
                </span>
              </div>
            </>
          )}
          <div className={showWarning ? 'relative shrink-0' : 'contents'}>
            {systemModelSelector(
              showWarning ? 'h-6 px-1.5 text-xs font-medium' : 'h-8 px-3 system-sm-medium',
            )}
          </div>
        </div>
        {canSetPluginPreferences && <UpdateSettingDialog category={PluginCategoryEnum.model} />}
      </div>
    </div>
  )

  if (canViewUsage && view === 'usage') {
    const heading = (
      <span className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="inline-flex items-center gap-1 rounded-md text-text-tertiary hover:text-text-primary focus-visible:outline-2 focus-visible:outline-state-accent-solid"
          onClick={() => void setView(null)}
        >
          <span aria-hidden className="i-ri-arrow-left-line size-4 rtl:rotate-180" />
          {t(($) => $['settings.provider'], { ns: 'navigation' })}
        </button>
        <span aria-hidden className="text-text-quaternary">
          /
        </span>
        {t(($) => $['hostedCredits.usage'], { ns: 'billing' })}
      </span>
    )
    const usage = (
      <>
        <QuotaPanel providers={providers} />
        <HostedCreditsLedger />
      </>
    )
    return (
      <div className="relative flex min-h-0 flex-1 flex-col">
        {layout ? (
          layout({ heading, body: usage, toolbar: null })
        ) : (
          <>
            <h1>{heading}</h1>
            {usage}
          </>
        )}
      </div>
    )
  }

  const body = (
    <ModelProviderPageBody
      onViewUsage={canViewUsage ? () => void setView('usage', { history: 'push' }) : undefined}
      providers={providers}
      filteredConfiguredProviders={filteredConfiguredProviders}
      filteredNotConfiguredProviders={filteredNotConfiguredProviders}
      isLoadingModelProviders={isLoadingModelProviders}
      showEmptyProvider={showEmptyProvider}
      showConfiguredProviders={showConfiguredProviders}
      showNotConfiguredProviders={showNotConfiguredProviders}
      marketplace={marketplace}
      searchText={searchText}
      pluginSummaryMap={pluginSummaryMap}
      onOpenMarketplace={onOpenMarketplace}
    />
  )

  if (layout)
    return <div className="relative flex min-h-0 flex-1 flex-col">{layout({ body, toolbar })}</div>

  return (
    <div className="relative">
      {toolbar}
      {body}
    </div>
  )
}

export default ModelProviderPage
