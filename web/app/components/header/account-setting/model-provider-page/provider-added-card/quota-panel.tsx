import type {
  ModelProviderCreditsResponse,
  ModelProviderSummaryResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { FC } from 'react'
import type { ModelProvider } from '../declarations'
import type { PluginManifestInMarket } from '@/app/components/plugins/types'
import type { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Meter, MeterIndicator, MeterTrack } from '@langgenius/dify-ui/meter'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useBoolean } from 'ahooks'
import * as React from 'react'
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'
import { PluginInstallPermissionProvider } from '@/app/components/plugins/install-plugin/components/plugin-install-permission-provider'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import InstallFromMarketplace from '@/app/components/plugins/install-plugin/install-from-marketplace'
import { reportRequestError } from '@/app/query-error-toast'
import { IS_DEV } from '@/config'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { fetchManifestFromMarketPlace, fetchPluginInfoFromMarketPlace } from '@/service/plugins'
import { PreferredProviderTypeEnum } from '../declarations'
import {
  MODEL_PROVIDER_QUOTA_GET_PAID,
  modelNameMap,
  providerKeyToPluginId,
  providerLogoMap,
} from '../utils'
import styles from './quota-panel.module.css'

const allProviders = MODEL_PROVIDER_QUOTA_GET_PAID.map((key) => ({
  key,
  logo: providerLogoMap[key],
}))

// TODO(subscription-downgrade-preview): Remove the Figma preview after verifying the credits API in development.
const exhaustedPaidCreditsPreview = {
  pool_type: 'paid',
  quota_limit: 2500,
  quota_used: 2500,
  remaining_credits: 0,
  is_unlimited: false,
  is_exhausted: true,
  exhausted_at: null,
  next_credit_reset_date: Date.UTC(2026, 10, 9, 12) / 1000,
} satisfies ModelProviderCreditsResponse

type QuotaPanelProps = {
  providers: Array<ModelProviderSummaryResponse | ModelProvider>
}

type MarketplacePluginToInstall = {
  manifest: PluginManifestInMarket
  uniqueIdentifier: string
}

const QuotaPanel: FC<QuotaPanelProps> = ({ providers }) => {
  const { t } = useTranslation(['common', 'modelProvider'])
  const quotaLabelId = useId()
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const { data: apiCreditPool, isPending: isCreditPoolPending } = useQuery(
    consoleQuery.workspaces.current.modelProviders.credits.get.queryOptions(),
  )
  const isCloud = deploymentEdition === 'CLOUD'
  const showPaidExhaustedPreview =
    IS_DEV &&
    isCloud &&
    subscriptionDowngradePreview.enabled &&
    subscriptionDowngradePreview.showExhaustedPaidCredits
  const creditPool = showPaidExhaustedPreview ? exhaustedPaidCreditsPreview : apiCreditPool
  const { data: trialModels = [], isPending: isTrialModelsPending } = useQuery(
    consoleQuery.trialModels.get.queryOptions({
      enabled: isCloud,
      select: (data) => data.trial_models,
    }),
  )
  const providerMap = useMemo(
    () => new Map(providers.map((p) => [p.provider, p.preferred_provider_type])),
    [providers],
  )
  const installedProvidersMap = useMemo(
    () => new Map(providers.map((p) => [p.provider, p.custom_configuration.available_credentials])),
    [providers],
  )
  const { formatMonthDay } = useTimestamp()
  const [selectedPlugin, setSelectedPlugin] = useState<MarketplacePluginToInstall | null>(null)
  const [loadingPluginId, setLoadingPluginId] = useState<string | null>(null)
  const [
    isShowInstallModal,
    { setTrue: showInstallFromMarketplace, setFalse: hideInstallFromMarketplace },
  ] = useBoolean(false)
  const { canInstallPlugin, canUpdatePlugin, currentDifyVersion } =
    useWorkspacePluginInstallPermission()
  const selectedPluginIdRef = useRef<string | null>(null)

  const handleIconClick = useCallback(
    async (key: ModelProviderQuotaGetPaid) => {
      if (loadingPluginId) return

      const isInstalled = providerMap.get(key)
      if (!isInstalled && canInstallPlugin) {
        const pluginId = providerKeyToPluginId[key]
        const [org, name] = pluginId.split('/')
        if (!org || !name) return

        setLoadingPluginId(pluginId)
        try {
          const pluginInfo = await fetchPluginInfoFromMarketPlace({ org, name })
          const uniqueIdentifier = pluginInfo.data.plugin.latest_package_identifier
          if (!uniqueIdentifier) return
          const manifest = await fetchManifestFromMarketPlace(uniqueIdentifier)
          setSelectedPlugin({
            manifest: {
              ...manifest.data.plugin,
              org,
              name,
              from: 'marketplace',
              icon: manifest.data.plugin.icon || 'marketplace',
            },
            uniqueIdentifier,
          })
          selectedPluginIdRef.current = pluginId
          showInstallFromMarketplace()
        } catch (error) {
          // Keep the provider actionable so the user can retry the marketplace request.
          reportRequestError(error)
        } finally {
          setLoadingPluginId(null)
        }
      }
    },
    [canInstallPlugin, loadingPluginId, providerMap, showInstallFromMarketplace],
  )

  useEffect(() => {
    if (isShowInstallModal && selectedPluginIdRef.current) {
      const isInstalled = providers.some((p) => p.provider.startsWith(selectedPluginIdRef.current!))
      if (isInstalled) {
        hideInstallFromMarketplace()
        selectedPluginIdRef.current = null
      }
    }
  }, [providers, isShowInstallModal, hideInstallFromMarketplace])

  const tipText = t(($) => $['modelProvider.card.tip'], {
    ns: 'modelProvider',
    modelNames: trialModels
      .map((key) => modelNameMap[key as keyof typeof modelNameMap])
      .filter(Boolean)
      .join(', '),
  })

  if ((!showPaidExhaustedPreview && isCreditPoolPending) || (isCloud && isTrialModelsPending)) {
    return (
      <div
        role="status"
        aria-label={t(($) => $.loading, { ns: 'common' })}
        className="relative h-16 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-third-party-model-bg-default ps-4 pe-2.5 pt-3 pb-2.5 shadow-xs"
      >
        <div className={cn('pointer-events-none absolute inset-0', styles.gridBg)} />
        <div className="relative">
          <div className="mb-0.5 flex h-4 items-center system-xs-medium-uppercase text-text-tertiary">
            {t(($) => $['modelProvider.quotaLabel'], { ns: 'modelProvider' })}
          </div>
          <div className="flex h-6 items-center motion-safe:animate-pulse">
            <SkeletonRectangle className="my-0 h-5 w-48" />
          </div>
        </div>
      </div>
    )
  }

  const quota =
    creditPool &&
    !creditPool.is_unlimited &&
    creditPool.remaining_credits !== null &&
    creditPool.remaining_credits >= 0 &&
    creditPool.quota_used !== null &&
    creditPool.quota_used >= 0 &&
    creditPool.quota_limit !== null &&
    creditPool.quota_limit >= 0
      ? {
          remaining: creditPool.remaining_credits,
          used: creditPool.quota_used,
          limit: creditPool.quota_limit,
        }
      : null
  const exhausted = quota?.remaining === 0
  const isTrial = creditPool?.pool_type === 'trial'
  const exhaustedAt = isTrial && exhausted ? creditPool?.exhausted_at : null
  const resetAt = creditPool?.pool_type === 'paid' ? creditPool.next_credit_reset_date : null
  const schedule = exhaustedAt
    ? t(($) => $['modelProvider.ranOutDate'], {
        ns: 'modelProvider',
        date: formatMonthDay(exhaustedAt),
        interpolation: { escapeValue: false },
      })
    : resetAt
      ? t(($) => $['modelProvider.resetDate'], {
          ns: 'modelProvider',
          date: formatMonthDay(resetAt),
          interpolation: { escapeValue: false },
        })
      : null
  const quotaLabel = t(($) => $['modelProvider.quotaLabel'], { ns: 'modelProvider' })

  return (
    <div className="flex min-w-0 shrink-0 flex-col gap-2 rounded-xl border border-divider-regular bg-background-default-subtle px-4 pt-2.5 pb-3.5 shadow-xs shadow-shadow-shadow-3">
      <div className="flex min-h-6 flex-wrap items-center justify-between gap-x-4 gap-y-1">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span id={quotaLabelId} className="system-sm-semibold-uppercase text-text-tertiary">
            {quotaLabel}
          </span>
          <Infotip>
            <InfotipTrigger
              aria-labelledby={quotaLabelId}
              iconVariant="information-2"
              size="lg"
              className="text-text-tertiary hover:text-text-secondary"
            />
            <InfotipContent aria-labelledby={quotaLabelId} className="max-w-75">
              {tipText}
            </InfotipContent>
          </Infotip>
          {(schedule || isTrial) && (
            <span aria-hidden className="h-3 w-px shrink-0 bg-effects-icon-border" />
          )}
          {schedule ? (
            <span className="system-xs-regular text-text-tertiary">{schedule}</span>
          ) : isTrial ? (
            <span className="inline-flex h-4 items-center rounded-[5px] border border-divider-deep bg-components-badge-bg-dimm px-1 system-2xs-medium-uppercase text-text-tertiary">
              {t(($) => $['modelProvider.quotaTrial'], { ns: 'modelProvider' })}
            </span>
          ) : null}
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {allProviders
            .filter(({ key }) => trialModels.includes(key))
            .map(({ key, logo }) => {
              const providerType = providerMap.get(key)
              const isLoadingPlugin = loadingPluginId === providerKeyToPluginId[key]
              const isConfigured = (installedProvidersMap.get(key)?.length ?? 0) > 0
              const tooltipText = !providerType
                ? t(($) => $['modelProvider.card.modelNotSupported'], {
                    modelName: modelNameMap[key],
                    ns: 'modelProvider',
                  })
                : isConfigured && providerType === PreferredProviderTypeEnum.custom
                  ? t(($) => $['modelProvider.card.modelAPI'], {
                      modelName: modelNameMap[key],
                      ns: 'modelProvider',
                    })
                  : t(($) => $['modelProvider.card.modelSupported'], {
                      modelName: modelNameMap[key],
                      ns: 'modelProvider',
                    })
              return (
                <Tooltip key={key}>
                  <TooltipTrigger
                    aria-label={tooltipText}
                    render={
                      <button
                        type="button"
                        aria-busy={isLoadingPlugin}
                        aria-disabled={isLoadingPlugin}
                        className={cn(
                          'relative size-6 shrink-0 rounded-lg border-0 bg-background-default-dodge p-0 focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden',
                          !providerType && canInstallPlugin && 'hover:opacity-80',
                        )}
                        onClick={() => handleIconClick(key)}
                      >
                        {'image' in logo ? (
                          <img
                            aria-hidden
                            src={logo.image.src}
                            width={24}
                            height={24}
                            alt=""
                            className="size-6 rounded-lg"
                          />
                        ) : (
                          <span
                            aria-hidden
                            className={cn(logo.iconClassName, 'size-6 rounded-lg')}
                          />
                        )}
                        {isLoadingPlugin && (
                          <span
                            aria-hidden
                            className="absolute inset-1 i-ri-loader-2-line animate-spin text-text-accent"
                          />
                        )}
                        <span
                          aria-hidden
                          className="pointer-events-none absolute inset-0 rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-avatar-mask-darkmode-dimmed"
                        />
                      </button>
                    }
                  />
                  <TooltipContent>{tooltipText}</TooltipContent>
                </Tooltip>
              )
            })}
        </div>
      </div>
      {creditPool?.is_unlimited && (
        <span className="text-2xl/7 font-semibold text-text-primary">
          {t(($) => $['license.unlimited'], { ns: 'common' })}
        </span>
      )}
      {quota && (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 system-sm-regular">
            <p className="flex flex-wrap items-baseline gap-x-2 text-text-tertiary">
              <span className="text-2xl leading-[1.2] font-bold text-text-primary">
                {quota.remaining}
              </span>
              {t(($) => $['modelProvider.quotaRemaining'], { ns: 'modelProvider' })}
            </p>
            <p className="flex flex-wrap items-baseline gap-x-1 text-text-tertiary">
              <span className="text-text-primary">
                <span>{quota.used}</span>{' '}
                {t(($) => $['modelProvider.used'], { ns: 'modelProvider' })}
              </span>
              <span>
                <span aria-hidden>/ </span>
                <span>{quota.limit}</span>{' '}
                {t(($) => $['modelProvider.quotaIncluded'], { ns: 'modelProvider' })}
              </span>
            </p>
          </div>
          {quota.limit > 0 && (
            <Meter
              aria-label={quotaLabel}
              value={Math.min(quota.used, quota.limit)}
              max={quota.limit}
            >
              <MeterTrack className="h-1.5 rounded-sm bg-background-body">
                <MeterIndicator
                  tone={exhausted ? 'error' : 'neutral'}
                  className={cn('rounded-sm', !exhausted && 'bg-state-accent-solid')}
                />
              </MeterTrack>
            </Meter>
          )}
        </div>
      )}
      {isShowInstallModal && selectedPlugin && canInstallPlugin && (
        <PluginInstallPermissionProvider
          canInstallPlugin={canInstallPlugin}
          canUpdatePlugin={canUpdatePlugin}
          currentDifyVersion={currentDifyVersion}
        >
          <InstallFromMarketplace
            manifest={selectedPlugin.manifest}
            uniqueIdentifier={selectedPlugin.uniqueIdentifier}
            onClose={hideInstallFromMarketplace}
            onSuccess={hideInstallFromMarketplace}
          />
        </PluginInstallPermissionProvider>
      )}
    </div>
  )
}

export default React.memo(QuotaPanel)
