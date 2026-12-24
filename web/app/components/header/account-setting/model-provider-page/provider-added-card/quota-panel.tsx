import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ComponentProps, MouseEvent, ReactNode } from 'react'
import type { ModelProvider } from '../declarations'
import type { PluginManifestInMarket } from '@/app/components/plugins/types'
import type { ModelProviderQuotaGetPaid } from '@/types/model-provider'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { memo, useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CreditsOverview } from '@/app/components/billing/hosted-credits/overview'
import { PluginInstallPermissionProvider } from '@/app/components/plugins/install-plugin/components/plugin-install-permission-provider'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import InstallFromMarketplace from '@/app/components/plugins/install-plugin/install-from-marketplace'
import { reportRequestError } from '@/app/query-error-toast'
import {
  fetchMarketplacePluginByIdentifier,
  fetchMarketplacePluginDetail,
} from '@/features/marketplace/lookups'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { formatNumber } from '@/utils/format'
import { PreferredProviderTypeEnum } from '../declarations'
import { ProviderLogo } from '../provider-logo'
import { MODEL_PROVIDER_QUOTA_GET_PAID, modelNameMap, providerKeyToPluginId } from '../utils'
import styles from './quota-panel.module.css'
import { useTrialCredits } from './use-trial-credits'

type QuotaInfotipProps = {
  tipText: string
}

const QuotaInfotip = ({ tipText }: QuotaInfotipProps) => {
  const handleClick = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation()
  }

  return (
    <Popover>
      <PopoverTrigger
        openOnHover
        aria-label={tipText}
        onClick={handleClick}
        className="ms-0.5 inline-flex size-3 shrink-0 items-center justify-center rounded-sm border-0 bg-transparent p-0"
      >
        <span
          aria-hidden
          className="i-ri-information-2-line size-3 text-text-tertiary hover:text-text-secondary"
        />
      </PopoverTrigger>
      <PopoverContent
        side="top"
        className="max-w-75 rounded-md px-3 py-2 system-xs-regular text-text-tertiary"
      >
        {tipText}
      </PopoverContent>
    </Popover>
  )
}

type QuotaPanelFrameProps = Omit<ComponentProps<'div'>, 'className'> & {
  exhausted?: boolean
  tip?: ReactNode
}

function QuotaPanelFrame({ exhausted = false, tip, children, ...props }: QuotaPanelFrameProps) {
  const { t } = useTranslation(['modelProvider'])

  return (
    <div
      {...props}
      className={cn(
        'relative h-16 min-w-18 shrink-0 overflow-hidden rounded-xl border-[0.5px] ps-4 pe-2.5 pt-3 pb-2.5 shadow-xs',
        exhausted
          ? 'border-state-destructive-border hover:bg-state-destructive-hover'
          : 'border-components-panel-border bg-third-party-model-bg-default',
      )}
    >
      <div className={cn('pointer-events-none absolute inset-0', styles.gridBg)} />
      <div className="relative">
        <div className="mb-0.5 flex h-4 items-center system-xs-medium-uppercase text-text-tertiary">
          {t(($) => $['modelProvider.quotaLabel'], { ns: 'modelProvider' })}
          {tip}
        </div>
        <div className="flex h-6 items-center justify-between gap-3">{children}</div>
      </div>
    </div>
  )
}

type QuotaPanelProps = {
  onViewUsage?: () => void
  providers: Array<ModelProviderSummaryResponse | ModelProvider>
}

type MarketplacePluginToInstall = {
  manifest: PluginManifestInMarket
  uniqueIdentifier: string
}

const QuotaPanel = ({ providers, onViewUsage }: QuotaPanelProps) => {
  const { t } = useTranslation(['billing', 'common', 'modelProvider'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const {
    usedCredits,
    totalCredits,
    isUnlimited,
    isKnown,
    isExhausted,
    isLoading,
    isFetching,
    refetch,
    exhaustedAt,
    nextCreditResetDate,
    meteredBalance,
  } = useTrialCredits()
  const isCloud = deploymentEdition === 'CLOUD'
  const { data: trialModels = [], isLoading: isTrialModelsLoading } = useQuery(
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
  const [installingPluginId, setInstallingPluginId] = useState<string | null>(null)
  const isShowInstallModal = installingPluginId !== null
  const hideInstallFromMarketplace = useCallback(() => {
    setInstallingPluginId(null)
  }, [])
  const { canInstallPlugin, canUpdatePlugin, currentDifyVersion } =
    useWorkspacePluginInstallPermission()

  const isInstallingPluginInstalled =
    installingPluginId !== null && providers.some((p) => p.provider.startsWith(installingPluginId))
  if (isInstallingPluginInstalled) {
    setInstallingPluginId(null)
  }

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
          const pluginInfo = await fetchMarketplacePluginDetail({ org, name })
          const uniqueIdentifier = pluginInfo.data.plugin.latest_package_identifier
          if (!uniqueIdentifier) return
          const manifest = await fetchMarketplacePluginByIdentifier(uniqueIdentifier)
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
          setInstallingPluginId(pluginId)
        } catch (error) {
          // Keep the provider actionable so the user can retry the marketplace request.
          reportRequestError(error)
        } finally {
          setLoadingPluginId(null)
        }
      }
    },
    [canInstallPlugin, loadingPluginId, providerMap],
  )

  const tipText = t(($) => $['modelProvider.card.tip'], {
    ns: 'modelProvider',
    modelNames: trialModels
      .map((key) => modelNameMap[key as keyof typeof modelNameMap])
      .filter(Boolean)
      .join(', '),
  })

  if (isLoading || isTrialModelsLoading) {
    return (
      <QuotaPanelFrame role="status" aria-label={t(($) => $.loading, { ns: 'common' })}>
        <SkeletonText className="w-48 system-xl-semibold" />
      </QuotaPanelFrame>
    )
  }

  const creditUsageTextClassName = isExhausted ? 'text-text-destructive' : 'text-text-secondary'

  const icons = (
    <div
      className={cn('flex items-center', meteredBalance ? 'flex-wrap gap-1.5' : 'shrink-0 gap-1')}
    >
      {MODEL_PROVIDER_QUOTA_GET_PAID.filter((key) => trialModels.includes(key)).map((key) => {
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
                    'relative size-6 border-0 bg-transparent p-0 focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                    !providerType && canInstallPlugin && 'hover:opacity-80',
                  )}
                  onClick={() => handleIconClick(key)}
                >
                  <ProviderLogo provider={key} size={24} />
                  {isLoadingPlugin && (
                    <span
                      aria-hidden
                      className="absolute inset-1 i-ri-loader-2-line animate-spin text-text-accent"
                    />
                  )}
                  {!providerType && (
                    <div className="absolute inset-0 rounded-md bg-background-default-dodge opacity-30" />
                  )}
                </button>
              }
            />
            <TooltipContent>{tooltipText}</TooltipContent>
          </Tooltip>
        )
      })}
    </div>
  )

  return (
    <>
      {meteredBalance ? (
        <CreditsOverview
          balance={meteredBalance}
          nextReset={nextCreditResetDate}
          info={tipText}
          providers={icons}
          onViewUsage={onViewUsage}
        />
      ) : (
        <QuotaPanelFrame exhausted={isExhausted} tip={<QuotaInfotip tipText={tipText} />}>
          <div className="flex min-w-0 items-center gap-1.5">
            <div className="flex shrink-0 items-baseline gap-1">
              {!isKnown ? (
                <span className="flex items-center gap-2 system-sm-regular text-text-tertiary">
                  <span role="alert">{t(($) => $['errorBoundary.title'], { ns: 'common' })}</span>
                  <Button size="sm" loading={isFetching} onClick={() => void refetch()}>
                    {t(($) => $['operation.retry'], { ns: 'common' })}
                  </Button>
                </span>
              ) : isUnlimited ? (
                <span className="system-xl-semibold text-text-secondary">
                  {t(($) => $['license.unlimited'], { ns: 'common' })}
                </span>
              ) : (
                <>
                  <span className={cn('system-xl-semibold', creditUsageTextClassName)}>
                    {formatNumber(usedCredits)}
                  </span>
                  <span className="text-base leading-6 font-normal text-text-tertiary">/</span>
                  <span className={cn('system-xl-semibold', creditUsageTextClassName)}>
                    {formatNumber(totalCredits)}
                  </span>
                  <span className={cn('system-md-medium', creditUsageTextClassName)}>
                    {t(($) => $['modelProvider.used'], { ns: 'modelProvider' })}
                  </span>
                </>
              )}
            </div>
            {isExhausted && exhaustedAt ? (
              <>
                <span aria-hidden className="shrink-0 system-sm-regular text-text-tertiary">
                  ·
                </span>
                <span className="min-w-0 truncate system-sm-regular text-text-tertiary">
                  {t(($) => $['modelProvider.ranOutDate'], {
                    ns: 'modelProvider',
                    date: formatMonthDay(exhaustedAt),
                    interpolation: { escapeValue: false },
                  })}
                </span>
              </>
            ) : null}
            {nextCreditResetDate ? (
              <>
                <span aria-hidden className="shrink-0 system-sm-regular text-text-tertiary">
                  ·
                </span>
                <span className="min-w-0 truncate system-sm-regular text-text-tertiary">
                  {t(($) => $['modelProvider.resetDate'], {
                    ns: 'modelProvider',
                    date: formatMonthDay(nextCreditResetDate),
                    interpolation: { escapeValue: false },
                  })}
                </span>
              </>
            ) : null}
          </div>
          {icons}
        </QuotaPanelFrame>
      )}
      {selectedPlugin && canInstallPlugin && (
        <PluginInstallPermissionProvider
          canInstallPlugin={canInstallPlugin}
          canUpdatePlugin={canUpdatePlugin}
          currentDifyVersion={currentDifyVersion}
        >
          <InstallFromMarketplace
            open={isShowInstallModal}
            manifest={selectedPlugin.manifest}
            uniqueIdentifier={selectedPlugin.uniqueIdentifier}
            onClose={hideInstallFromMarketplace}
            onSuccess={hideInstallFromMarketplace}
          />
        </PluginInstallPermissionProvider>
      )}
    </>
  )
}

export default memo(QuotaPanel)
