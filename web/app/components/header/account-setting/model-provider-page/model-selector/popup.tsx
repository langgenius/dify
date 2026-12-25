import type { ModelProviderSummaryListResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelSelectorPreviewPayload } from './popup-item'
import type {
  ModelSelectorModel,
  ModelSelectorModelPredicate,
  ModelSelectorProvider,
  ModelSelectorValue,
} from './types'
import type { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { Badge } from '@langgenius/dify-ui/badge'
import {
  createPreviewCardHandle,
  PreviewCard,
  PreviewCardContent,
} from '@langgenius/dify-ui/preview-card'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import checkTaskStatus from '@/app/components/plugins/install-plugin/base/check-task-status'
import useRefreshPluginList from '@/app/components/plugins/install-plugin/hooks/use-refresh-plugin-list'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { PluginCategoryEnum, TaskStatus } from '@/app/components/plugins/types'
import { reportRequestError } from '@/app/query-error-toast'
import { useMarketplace } from '@/features/marketplace/client'
import { fetchMarketplacePluginDetail } from '@/features/marketplace/lookups'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { renderI18nObject } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { CustomConfigurationStatusEnum, ModelFeatureEnum, ModelTypeEnum } from '../declarations'
import { useLanguage } from '../hooks'
import ModelIcon from '../model-icon'
import CreditsExhaustedAlert from '../provider-added-card/model-auth-dropdown/credits-exhausted-alert'
import { useTrialCredits } from '../provider-added-card/use-trial-credits'
import { providerSupportsCredits } from '../supports-credits'
import {
  MODEL_PROVIDER_QUOTA_GET_PAID,
  modelTypeFormat,
  providerKeyToPluginId,
  sizeFormat,
} from '../utils'
import FeatureIcon from './feature-icon'
import MarketplaceSection from './marketplace-section'
import { createModelSelectorSearchIndex, filterModelSelectorModels } from './model-search'
import ModelSelectorEmptyState from './popup-empty-state'
import PopupItem from './popup-item'
import {
  CompatibleModelsNotice,
  ModelProviderSettingsFooter,
  ModelSelectorScrollBody,
  ModelSelectorSearchHeader,
  ShowIncompatibleModelsButton,
} from './popup-layout'

const EMPTY_MODEL_PROVIDERS: ModelProviderSummaryListResponse['data'] = []
const EMPTY_MODEL_PROVIDER_PLUGINS: ModelProviderSummaryListResponse['plugins'] = {}

export type PopupProps = {
  defaultModel?: ModelSelectorValue
  inputValue: string
  modelList: ModelSelectorProvider[]
  scopeFeatures?: readonly string[]
  onOpenProviderSettings?: () => void
  modelPredicate?: ModelSelectorModelPredicate
  modelSuggestionPredicate?: ModelSelectorModelPredicate
  onConfigureEmptyState: () => void
  onInputValueChange: (value: string) => void
  onSelect: (provider: string, model: ModelSelectorModel) => void
  onHide: () => void
}
function Popup({
  defaultModel,
  inputValue,
  modelList,
  scopeFeatures = [],
  onOpenProviderSettings,
  modelPredicate,
  modelSuggestionPredicate,
  onConfigureEmptyState,
  onInputValueChange,
  onSelect,
  onHide,
}: PopupProps) {
  const { t } = useTranslation(['common', 'modelProvider'])
  const language = useLanguage()
  const [previewCardHandle] = useState(() => createPreviewCardHandle<ModelSelectorPreviewPayload>())
  const [marketplaceCollapsed, setMarketplaceCollapsed] = useState(false)
  const [showIncompatibleModels, setShowIncompatibleModels] = useState(false)
  const { data: providerSummary } = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions(),
  )
  const modelProviders = providerSummary?.data ?? EMPTY_MODEL_PROVIDERS
  const modelProviderPlugins = providerSummary?.plugins ?? EMPTY_MODEL_PROVIDER_PLUGINS
  const marketplace = useMarketplace()
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const { mutateAsync: installPackageFromMarketPlace } = useMutation(
    consoleQuery.workspaces.current.plugin.install.marketplace.post.mutationOptions(),
  )
  const { refreshPluginList } = useRefreshPluginList()
  const { canInstall: canInstallPlugin } = usePluginAccess()
  const [installingProvider, setInstallingProvider] = useState<ModelProviderQuotaGetPaid | null>(
    null,
  )
  const { isExhausted: isCreditsExhausted } = useTrialCredits()
  const { data: trialModels = [] } = useQuery(
    consoleQuery.trialModels.get.queryOptions({
      enabled: deploymentEdition === 'CLOUD',
      select: (data) => data.trial_models,
    }),
  )
  const installedProviderMap = useMemo(
    () => new Map(modelProviders.map((provider) => [provider.provider, provider])),
    [modelProviders],
  )
  const aiCreditVisibleProviders = useMemo(() => {
    if (!marketplace || isCreditsExhausted) return new Set<string>()

    return new Set(
      modelProviders
        .filter((provider) => providerSupportsCredits(provider, trialModels, deploymentEdition))
        .map((provider) => provider.provider),
    )
  }, [deploymentEdition, marketplace, isCreditsExhausted, modelProviders, trialModels])
  const showCreditsExhaustedAlert =
    marketplace !== null &&
    isCreditsExhausted &&
    modelProviders.some((provider) =>
      providerSupportsCredits(provider, trialModels, deploymentEdition),
    )
  const hasApiKeyFallback = modelProviders.some((provider) => {
    const isApiKeyActive =
      provider.custom_configuration?.status === CustomConfigurationStatusEnum.active
    return (
      isApiKeyActive &&
      provider.custom_configuration.current_credential_usable &&
      providerSupportsCredits(provider, trialModels, deploymentEdition)
    )
  })

  const handleInstallPlugin = useCallback(
    async (key: ModelProviderQuotaGetPaid) => {
      if (!marketplace || !canInstallPlugin || installingProvider) return
      const pluginId = providerKeyToPluginId[key]
      const [org, name] = pluginId.split('/')
      if (!org || !name) return
      setInstallingProvider(key)
      return await runWithCleanup(
        async () => {
          try {
            const pluginInfo = await fetchMarketplacePluginDetail({ org, name })
            const uniqueIdentifier = pluginInfo.data.plugin.latest_package_identifier
            if (!uniqueIdentifier) return
            const { all_installed, task_id } = await installPackageFromMarketPlace({
              body: { plugin_unique_identifiers: [uniqueIdentifier] },
            })
            if (!all_installed) {
              const { check } = checkTaskStatus()
              let status: TaskStatus
              try {
                ;({ status } = await check({
                  taskId: task_id,
                  pluginUniqueIdentifier: uniqueIdentifier,
                }))
              } catch (error) {
                // The install request is a mutation and reports its own failure; the status poll is not.
                reportRequestError(error)
                return
              }
              if (status !== TaskStatus.success) return
            }
            refreshPluginList({ category: PluginCategoryEnum.model })
          } catch (error) {
            // The marketplace lookup is a plain request; the install mutation already reported itself.
            reportRequestError(error)
          }
        },
        () => {
          setInstallingProvider(null)
        },
      )
    },
    [
      marketplace,
      canInstallPlugin,
      installPackageFromMarketPlace,
      installingProvider,
      refreshPluginList,
    ],
  )

  const installedModelList = useMemo(() => {
    const modelMap = new Map(modelList.map((model) => [model.provider, model]))
    const installedMarketplaceModels = MODEL_PROVIDER_QUOTA_GET_PAID.flatMap<ModelSelectorProvider>(
      (providerKey) => {
        const installedProvider = installedProviderMap.get(providerKey)

        if (!installedProvider) return []

        const matchedModel = modelMap.get(providerKey)
        if (matchedModel) return [matchedModel]

        if (!aiCreditVisibleProviders.has(providerKey)) return []

        return [
          {
            provider: installedProvider.provider,
            icon_small: installedProvider.icon_small,
            icon_small_dark: installedProvider.icon_small_dark,
            label: installedProvider.label,
            models: [],
          },
        ]
      },
    )
    const otherModels = modelList.filter(
      (model) =>
        !MODEL_PROVIDER_QUOTA_GET_PAID.includes(model.provider as ModelProviderQuotaGetPaid),
    )

    return [...installedMarketplaceModels, ...otherModels]
  }, [aiCreditVisibleProviders, installedProviderMap, modelList])

  const searchIndex = useMemo(
    () => createModelSelectorSearchIndex(installedModelList, language),
    [installedModelList, language],
  )
  const filteredModelList = useMemo(
    () =>
      filterModelSelectorModels({
        aiCreditVisibleProviders,
        defaultModel,
        inputValue,
        installedModelList,
        modelPredicate: showIncompatibleModels ? undefined : modelPredicate,
        scopeFeatures,
        searchIndex,
      }),
    [
      aiCreditVisibleProviders,
      defaultModel,
      inputValue,
      installedModelList,
      modelPredicate,
      scopeFeatures,
      searchIndex,
      showIncompatibleModels,
    ],
  )
  const shouldShowModelPredicateReveal = !!modelPredicate

  const marketplaceProviders = useMemo(() => {
    if (!marketplace) return []

    const installedPluginIds = new Set(
      Object.values(modelProviderPlugins).map((plugin) => plugin.plugin_id),
    )
    return MODEL_PROVIDER_QUOTA_GET_PAID.filter(
      (key) => !installedPluginIds.has(providerKeyToPluginId[key]),
    )
  }, [marketplace, modelProviderPlugins])

  const searchStatus =
    !filteredModelList.length && installedModelList.length > 0
      ? t(($) => $['modelProvider.selector.noModelFoundForSearch'], {
          ns: 'modelProvider',
          query: inputValue,
        })
      : null
  const handleClosePreviewCard = useCallback(() => {
    previewCardHandle.close()
  }, [previewCardHandle])

  return (
    <>
      <ModelSelectorSearchHeader inputValue={inputValue} onInputValueChange={onInputValueChange} />
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        <ModelSelectorScrollBody
          label={t(($) => $['modelProvider.models'], { ns: 'modelProvider' })}
        >
          {showCreditsExhaustedAlert && (
            <CreditsExhaustedAlert hasApiKeyFallback={hasApiKeyFallback} />
          )}
          <div className="pb-1">
            {filteredModelList.map((model) => (
              <PopupItem
                key={model.provider}
                defaultModel={defaultModel}
                model={model}
                modelPredicate={modelPredicate}
                modelSuggestionPredicate={modelSuggestionPredicate}
                previewCardHandle={previewCardHandle}
                onPreviewCardClose={handleClosePreviewCard}
                onSelect={onSelect}
                onHide={onHide}
              />
            ))}
          </div>
          <div className="pb-1">
            {!filteredModelList.length && !installedModelList.length && (
              <ModelSelectorEmptyState onConfigure={onConfigureEmptyState} />
            )}
            <div
              role="status"
              aria-live="polite"
              aria-atomic="true"
              className={
                searchStatus
                  ? 'px-3 py-1.5 text-center text-xs/4.5 break-all text-text-tertiary'
                  : 'h-0'
              }
            >
              {searchStatus}
            </div>
            {scopeFeatures.length > 0 && <CompatibleModelsNotice />}
            {shouldShowModelPredicateReveal && (
              <ShowIncompatibleModelsButton
                showIncompatibleModels={showIncompatibleModels}
                onClick={() => setShowIncompatibleModels((value) => !value)}
              />
            )}
            {marketplace && (
              <MarketplaceSection
                marketplace={marketplace}
                marketplaceProviders={marketplaceProviders}
                marketplaceCollapsed={marketplaceCollapsed}
                installingProvider={installingProvider}
                canInstallPlugin={canInstallPlugin}
                onMarketplaceCollapsedChange={setMarketplaceCollapsed}
                onInstallPlugin={handleInstallPlugin}
              />
            )}
          </div>
        </ModelSelectorScrollBody>
        {onOpenProviderSettings && (
          <ModelProviderSettingsFooter onOpenSettings={onOpenProviderSettings} />
        )}
      </div>
      <PreviewCard handle={previewCardHandle}>
        {({ payload }) => (
          <ModelSelectorPreviewCard
            capabilitiesLabel={t(($) => $['model.capabilities'], { ns: 'common' })}
            language={language}
            payload={payload}
          />
        )}
      </PreviewCard>
    </>
  )
}

type ModelSelectorPreviewCardProps = {
  capabilitiesLabel: string
  language: string
  payload?: ModelSelectorPreviewPayload
}

function ModelSelectorPreviewCard({
  capabilitiesLabel,
  language,
  payload,
}: ModelSelectorPreviewCardProps) {
  if (!payload) return null

  const { provider, modelItem } = payload
  const modelTypesWithCapabilities: ModelTypeEnum[] = [
    ModelTypeEnum.textGeneration,
    ModelTypeEnum.textEmbedding,
    ModelTypeEnum.rerank,
  ]

  return (
    <PreviewCardContent
      side="right"
      className="w-51.5 bg-components-panel-bg-blur p-3 shadow-none backdrop-blur-xs"
    >
      <div className="flex flex-col gap-1">
        <div className="flex flex-col items-start gap-2">
          <ModelIcon className="size-5 shrink-0" provider={provider} modelName={modelItem.model} />
          <div className="system-md-medium text-wrap wrap-break-word text-text-primary">
            {renderI18nObject(modelItem.label, language)}
          </div>
        </div>
        <div className="flex flex-wrap gap-1">
          {!!modelItem.model_type && <Badge>{modelTypeFormat(modelItem.model_type)}</Badge>}
          {!!modelItem.model_properties.mode && (
            <Badge>{(modelItem.model_properties.mode as string).toLocaleUpperCase()}</Badge>
          )}
          {!!modelItem.model_properties.context_size && (
            <Badge>{sizeFormat(modelItem.model_properties.context_size as number)}</Badge>
          )}
        </div>
        {modelTypesWithCapabilities.includes(modelItem.model_type as ModelTypeEnum) &&
          modelItem.features?.some((feature) =>
            [
              ModelFeatureEnum.vision,
              ModelFeatureEnum.audio,
              ModelFeatureEnum.video,
              ModelFeatureEnum.document,
            ].some((supportedFeature) => supportedFeature === feature),
          ) && (
            <div className="pt-2">
              <div className="mb-1 system-2xs-medium-uppercase text-text-tertiary">
                {capabilitiesLabel}
              </div>
              <div className="flex flex-wrap gap-1">
                {modelItem.features?.map((feature) => (
                  <FeatureIcon key={feature} feature={feature} showFeaturesLabel />
                ))}
              </div>
            </div>
          )}
      </div>
    </PreviewCardContent>
  )
}

export default Popup
