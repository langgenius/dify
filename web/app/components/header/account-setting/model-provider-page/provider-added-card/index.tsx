import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelProvider } from '../declarations'
import type { ModelProviderPluginSummary } from '../model-provider-page-body'
import type { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useLayoutEffect, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { renderI18nObject } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'
import { invalidateInstalledPluginList } from '@/service/plugin-refresh'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import {
  canConfigureModelsAtom,
  useModelProviderListExpanded,
  useSetModelProviderListExpanded,
} from '../atoms'
import { ConfigurationMethodEnum } from '../declarations'
import { useLanguage } from '../hooks'
import ProviderIcon from '../provider-icon'
import {
  MODEL_PROVIDER_QUOTA_GET_PAID,
  modelTypeFormat,
  normalizeModelProviderModelsResponse,
} from '../utils'
import CredentialPanel from './credential-panel'
import { CustomModelActions } from './custom-model-actions'
import ModelList from './model-list'
import ProviderCardActions from './provider-card-actions'

type ProviderAddedCardProps = {
  notConfigured?: boolean
  provider: ModelProviderSummaryResponse | ModelProvider
  pluginSummary?: ModelProviderPluginSummary
}

export default function ProviderAddedCard({
  notConfigured,
  provider,
  pluginSummary,
}: ProviderAddedCardProps) {
  const { t } = useTranslation(['modelProvider'])
  const {
    data: { deploymentEdition, rbacEnabled },
  } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition, rbac_enabled }) => ({
      deploymentEdition: deployment_edition,
      rbacEnabled: rbac_enabled,
    }),
  })
  const language = useLanguage()
  const queryClient = useQueryClient()
  const currentProviderName = provider.provider
  const expanded = useModelProviderListExpanded(currentProviderName)
  const setExpanded = useSetModelProviderListExpanded(currentProviderName)
  const supportsPredefinedModel = provider.configurate_methods.some(
    (method) => method === ConfigurationMethodEnum.predefinedModel,
  )
  const supportsCustomizableModel = provider.configurate_methods.some(
    (method) => method === ConfigurationMethodEnum.customizableModel,
  )
  const systemConfig = provider.system_configuration
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)
  const {
    data: modelList,
    isFetching: loading,
    refetch: refetchModelList,
  } = useQuery(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.get.queryOptions({
      input: { params: { provider: currentProviderName } },
      enabled: expanded && canConfigureModels,
      refetchOnWindowFocus: false,
      select: normalizeModelProviderModelsResponse,
    }),
  )
  const showCollapsedSection = !canConfigureModels || !expanded || !modelList
  const collapsedButtonRef = useRef<HTMLButtonElement>(null)
  const restoreFocusAfterCollapseRef = useRef(false)

  useLayoutEffect(() => {
    if (!showCollapsedSection || !restoreFocusAfterCollapseRef.current) return

    collapsedButtonRef.current?.focus()
    restoreFocusAfterCollapseRef.current = false
  }, [showCollapsedSection])
  const showModelProvider =
    systemConfig.enabled &&
    MODEL_PROVIDER_QUOTA_GET_PAID.includes(currentProviderName as ModelProviderQuotaGetPaid) &&
    deploymentEdition === 'CLOUD'
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const canAccessCredentials = rbacEnabled
    ? canUseCredential || canCreateCredential || canManageCredential
    : canManageCredential
  const showCredential = supportsPredefinedModel && canAccessCredentials
  const showCustomModelActions = supportsCustomizableModel && canConfigureModels

  const refreshModelList = (targetProviderName: string) => {
    if (targetProviderName !== currentProviderName) return

    if (!expanded) setExpanded(true)

    refetchModelList().catch(() => {})
  }

  const refreshPluginData = async () => {
    await Promise.all([
      invalidateQueryKeys(queryClient, [
        consoleQuery.workspaces.current.modelProviders.summary.get.key(),
        consoleQuery.workspaces.current.modelProviders.get.key(),
      ]),
      invalidateInstalledPluginList(queryClient, PluginCategoryEnum.model),
    ])
  }

  const handleOpenModelList = () => {
    if (!expanded) {
      setExpanded(true)
      return
    }
    if (!loading) refetchModelList().catch(() => {})
  }

  const handleCollapseModelList = () => {
    restoreFocusAfterCollapseRef.current = true
    setExpanded(false)
  }

  const providerLabel = renderI18nObject(provider.label, language)

  return (
    <div
      data-testid="provider-added-card"
      className={cn(
        'rounded-xl border-[0.5px] border-divider-regular bg-third-party-model-bg-default shadow-xs',
        currentProviderName === 'langgenius/openai/openai' && 'bg-third-party-model-bg-openai',
        currentProviderName === 'langgenius/anthropic/anthropic' &&
          'bg-third-party-model-bg-anthropic',
      )}
    >
      <div className="flex rounded-t-xl py-2 ps-3 pe-2">
        <div className="grow px-1 pt-1 pb-0.5">
          <div className="mb-2 flex items-center gap-1">
            <ProviderIcon provider={provider} />
            {pluginSummary && (
              <ProviderCardActions
                summary={pluginSummary}
                providerLabel={providerLabel}
                onUpdate={refreshPluginData}
              />
            )}
          </div>
          <div className="flex gap-0.5">
            {provider.supported_model_types.map((modelType) => (
              <Badge key={modelType}>{modelTypeFormat(modelType)}</Badge>
            ))}
          </div>
        </div>
        {showCredential && <CredentialPanel provider={provider} />}
      </div>
      {showCollapsedSection && (
        <div className="group flex items-center justify-between border-t border-t-divider-subtle py-1.5 ps-2 pe-2.75 system-xs-medium text-text-tertiary">
          {canConfigureModels && (showModelProvider || !notConfigured) && (
            <button
              ref={collapsedButtonRef}
              type="button"
              className="flex h-6 items-center rounded-lg border-none bg-transparent ps-1 pe-1.5 text-start outline-hidden hover:bg-components-button-ghost-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={handleOpenModelList}
            >
              {modelList?.length
                ? t(($) => $['modelProvider.modelsNum'], {
                    ns: 'modelProvider',
                    num: modelList.length,
                  })
                : t(($) => $['modelProvider.showModels'], { ns: 'modelProvider' })}
              {!loading && (
                <div className="i-ri-arrow-right-s-line size-4 rtl:rotate-180" aria-hidden="true" />
              )}
              {loading && <div className="ms-0.5 i-ri-loader-2-line size-3 animate-spin" />}
            </button>
          )}
          {!showModelProvider && notConfigured && (
            <div className="flex h-6 items-center ps-1 pe-1.5">
              <div className="me-1 i-ri-information-2-fill size-4 text-text-accent" />
              <span className="system-xs-medium text-text-secondary">
                {t(($) => $['modelProvider.configureTip'], { ns: 'modelProvider' })}
              </span>
            </div>
          )}
          {showCustomModelActions && (
            <div className="flex grow justify-end">
              <CustomModelActions provider={provider} />
            </div>
          )}
        </div>
      )}
      {!showCollapsedSection && (
        <ModelList
          provider={provider}
          models={modelList}
          onCollapse={handleCollapseModelList}
          onChange={refreshModelList}
        />
      )}
    </div>
  )
}
