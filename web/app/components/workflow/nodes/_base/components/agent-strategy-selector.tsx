import type { AgentProviderResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ReactNode } from 'react'
import type { Strategy } from './agent-strategy'
import type {
  ListProps,
  ListRef,
} from '@/app/components/workflow/block-selector/marketplace-plugin/list'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTitle, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useTimeout } from '@langgenius/dify-ui/use-timeout'
import { useQuery } from '@tanstack/react-query'
import { lazy, memo, Suspense, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { SearchInput } from '@/app/components/base/search-input'
import { TextLink } from '@/app/components/base/text-link'
import useGetIcon from '@/app/components/plugins/install-plugin/base/use-get-icon'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import {
  MARKETPLACE_PANEL_CACHE_OPTIONS,
  useMarketplacePlugins,
} from '@/app/components/plugins/marketplace/query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import PluginList from '@/app/components/workflow/block-selector/marketplace-plugin/list'
import { useGetLanguage } from '@/context/i18n'
import { useMarketplace } from '@/features/marketplace/client'
import { renderI18nObject } from '@/i18n/metadata'
import { consoleQuery } from '@/service/console'
import { BlockListSkeleton } from '../../../block-selector/block-list-skeleton'
import { ViewType } from '../../../block-selector/types'
import ViewTypeSelect from '../../../block-selector/view-type-select'
import { useStrategyInfo } from '../../agent/use-config'
import { InstallPluginButton } from './install-plugin-button'
import { SwitchPluginVersion } from './switch-plugin-version'

const DEFAULT_TAGS: ListProps['tags'] = []

const AgentStrategyList = lazy(() =>
  import('./agent-strategy-list').then((module) => ({ default: module.AgentStrategyList })),
)

const NotFoundWarn = (props: { title: string; description: ReactNode }) => {
  const { title, description } = props
  const { t } = useTranslation(['workflowAgent'])
  return (
    <Infotip>
      <InfotipTrigger
        aria-label={title}
        iconVariant="warning"
        size="lg"
        className="text-text-destructive"
      />
      <InfotipContent className="w-45">
        <div className="space-y-1">
          <InfotipTitle className="font-semibold text-text-primary">{title}</InfotipTitle>
          <p>{description}</p>
          <p>
            <TextLink render={<Link to="/plugins" />}>
              {t(($) => $['nodes.agent.linkToPlugin'], { ns: 'workflowAgent' })}
            </TextLink>
          </p>
        </div>
      </InfotipContent>
    </Infotip>
  )
}

type AgentStrategyPickerContentProps = {
  providers: AgentProviderResponse[] | undefined
  viewType: ViewType
  onViewTypeChange: (viewType: ViewType) => void
  onSelect: (value: Strategy) => void
}

const AgentStrategyPickerContent = ({
  providers,
  viewType,
  onViewTypeChange,
  onSelect,
}: AgentStrategyPickerContentProps) => {
  const marketplace = useMarketplace()
  const language = useGetLanguage()
  const { t } = useTranslation(['workflowAgent'])
  const [query, setQuery] = useState('')
  const filteredProviders = useMemo(() => {
    return (providers ?? []).filter((provider) =>
      provider.declaration.identity.name.toLowerCase().includes(query.toLowerCase()),
    )
  }, [query, providers])

  const wrapElemRef = useRef<HTMLDivElement>(null)

  // The marketplace list follows the last non-empty search, 500 ms after typing stops.
  const [marketplaceQueryText, setMarketplaceQueryText] = useState<string>()
  const searchMarketplaceTimeout = useTimeout()
  const { data: marketplacePluginsData } = useMarketplacePlugins(
    marketplaceQueryText === undefined
      ? undefined
      : { query: marketplaceQueryText, category: PluginCategoryEnum.agent },
    { keepPreviousResults: false, ...MARKETPLACE_PANEL_CACHE_OPTIONS },
  )
  const notInstalledPlugins = useMemo(() => {
    const installedPluginIds = new Set((providers ?? []).map((provider) => provider.plugin_id))
    return (marketplacePluginsData?.pages.flatMap((page) => page.plugins) ?? []).filter(
      (plugin) => !installedPluginIds.has(plugin.plugin_id),
    )
  }, [marketplacePluginsData, providers])

  const handleQueryChange = (nextQuery: string) => {
    setQuery(nextQuery)
    if (marketplace && nextQuery) {
      searchMarketplaceTimeout.start(500, () => {
        setMarketplaceQueryText(nextQuery)
      })
      return
    }
    searchMarketplaceTimeout.clear()
  }

  const pluginRef = useRef<ListRef>(null)

  return (
    <div className="w-97 overflow-hidden rounded-md border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow">
      <header className="flex gap-1 p-2">
        <SearchInput
          placeholder={t(($) => $['nodes.agent.strategy.searchPlaceholder'], {
            ns: 'workflowAgent',
          })}
          value={query}
          onValueChange={handleQueryChange}
          className="w-full"
        />
        <ViewTypeSelect viewType={viewType} onChange={onViewTypeChange} />
      </header>
      <div
        className="relative flex w-full flex-col overflow-hidden md:max-h-75 xl:max-h-100 2xl:max-h-141"
        ref={wrapElemRef}
      >
        <Suspense
          fallback={
            filteredProviders.length ? (
              <BlockListSkeleton
                rows={filteredProviders.length}
                className="h-full max-h-full max-w-none overflow-hidden"
              />
            ) : (
              <LoadingPlaceholder className="h-38.5" />
            )
          }
        >
          <AgentStrategyList
            providers={filteredProviders}
            viewType={viewType}
            onSelect={(provider, strategy) => {
              onSelect({
                agent_strategy_name: strategy.identity.name,
                agent_strategy_provider_name: provider.declaration.identity.name,
                agent_strategy_label: renderI18nObject(strategy.identity.label, language),
                agent_output_schema: strategy.output_schema,
                plugin_unique_identifier: provider.plugin_unique_identifier,
                meta: provider.meta,
              })
            }}
            className="h-full max-h-full max-w-none overflow-y-auto"
          />
        </Suspense>
        {marketplace && (
          <PluginList
            marketplace={marketplace}
            ref={pluginRef}
            wrapElemRef={wrapElemRef}
            list={notInstalledPlugins}
            searchText={query}
            tags={DEFAULT_TAGS}
            category={PluginCategoryEnum.agent}
            disableMaxWidth
          />
        )}
      </div>
    </div>
  )
}

type AgentStrategySelectorProps = {
  value?: Strategy
  onChange: (value?: Strategy) => void
}

export const AgentStrategySelector = memo((props: AgentStrategySelectorProps) => {
  const { value, onChange } = props
  const [open, setOpen] = useState(false)
  const [viewType, setViewType] = useState<ViewType>(ViewType.flat)
  const { data: providers } = useQuery(
    consoleQuery.workspaces.current.agentProviders.get.queryOptions(),
  )
  const { getIconUrl } = useGetIcon()
  const { strategyStatus } = useStrategyInfo(
    value?.agent_strategy_provider_name,
    value?.agent_strategy_name,
  )

  const showPluginNotInstalledWarn =
    strategyStatus?.plugin?.source === 'external' && !strategyStatus.plugin.installed && !!value

  const showUnsupportedStrategy =
    strategyStatus?.plugin.source === 'external' && !strategyStatus?.isExistInPlugin && !!value

  const showSwitchVersion =
    !strategyStatus?.isExistInPlugin &&
    strategyStatus?.plugin.source === 'marketplace' &&
    strategyStatus.plugin.installed &&
    !!value

  const showInstallButton =
    !strategyStatus?.isExistInPlugin &&
    strategyStatus?.plugin.source === 'marketplace' &&
    !strategyStatus.plugin.installed &&
    !!value

  const selectedProvider = providers?.find(
    (provider) => provider.declaration.identity.name === value?.agent_strategy_provider_name,
  )
  const identity = selectedProvider?.declaration.identity
  const { t } = useTranslation(['workflowAgent'])

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <div className="flex h-8 w-full items-center gap-0.5 rounded-lg bg-components-input-bg-normal p-1 select-none hover:bg-state-base-hover-alt">
            {value && (
              <div className="flex size-6 items-center justify-center">
                <PluginIdentityIcon
                  size={20}
                  src={identity?.icon ? getIconUrl(identity.icon) : undefined}
                  darkSrc={identity?.icon_dark ? getIconUrl(identity.icon_dark) : undefined}
                  category="agent-strategy"
                />
              </div>
            )}
            <p
              className={cn(
                value
                  ? 'text-components-input-text-filled'
                  : 'text-components-input-text-placeholder',
                'px-1 text-xs',
              )}
            >
              {value?.agent_strategy_label ||
                t(($) => $['nodes.agent.strategy.selectTip'], { ns: 'workflowAgent' })}
            </p>
            <div className="ms-auto flex items-center gap-1">
              {showInstallButton && value?.plugin_unique_identifier && (
                <InstallPluginButton
                  onClick={(e) => e.stopPropagation()}
                  size="sm"
                  uniqueIdentifier={value.plugin_unique_identifier}
                />
              )}
              {showPluginNotInstalledWarn ? (
                <NotFoundWarn
                  title={t(($) => $['nodes.agent.pluginNotInstalled'], { ns: 'workflowAgent' })}
                  description={t(($) => $['nodes.agent.pluginNotInstalledDesc'], {
                    ns: 'workflowAgent',
                  })}
                />
              ) : showUnsupportedStrategy ? (
                <NotFoundWarn
                  title={t(($) => $['nodes.agent.unsupportedStrategy'], { ns: 'workflowAgent' })}
                  description={t(($) => $['nodes.agent.strategyNotFoundDesc'], {
                    ns: 'workflowAgent',
                  })}
                />
              ) : (
                <span
                  className="i-ri-arrow-down-s-line size-4 text-text-tertiary"
                  aria-hidden="true"
                />
              )}
              {showSwitchVersion && value?.plugin_unique_identifier && (
                <SwitchPluginVersion
                  uniqueIdentifier={value.plugin_unique_identifier}
                  tooltip={
                    <div className="w-45 space-y-1 text-xs">
                      <h3 className="font-semibold text-text-primary">
                        {t(($) => $['nodes.agent.unsupportedStrategy'], { ns: 'workflowAgent' })}
                      </h3>
                      <p className="text-text-tertiary">
                        {t(($) => $['nodes.agent.strategyNotFoundDescAndSwitchVersion'], {
                          ns: 'workflowAgent',
                        })}
                      </p>
                    </div>
                  }
                />
              )}
            </div>
          </div>
        }
      />
      <PopoverContent
        sideOffset={0}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <AgentStrategyPickerContent
          providers={providers}
          viewType={viewType}
          onViewTypeChange={setViewType}
          onSelect={(nextValue) => {
            onChange(nextValue)
            setOpen(false)
          }}
        />
      </PopoverContent>
    </Popover>
  )
})

AgentStrategySelector.displayName = 'AgentStrategySelector'
