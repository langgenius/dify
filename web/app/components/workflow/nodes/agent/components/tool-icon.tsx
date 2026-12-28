import type { CollectionProviderType } from '@/app/components/tools/types'
import { cn } from '@langgenius/dify-ui/cn'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery } from '@tanstack/react-query'
import { memo, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { selectToolsWithProvider } from '@/app/components/tools/utils/query-select'
import { findToolProvider, getToolProviders } from '@/app/components/workflow/utils/tool-provider'
import { getMarketplacePluginIconUrl } from '@/features/marketplace/api'
import { consoleQuery } from '@/service/console'
import { correctToolProvider } from '@/utils'

type Status = 'not-installed' | 'not-authorized' | undefined

export type ToolIconProps = {
  id: string
  providerName: string
  providerId?: string
  providerType?: CollectionProviderType
  pluginId?: string
}

export const ToolIcon = memo(
  ({ providerName, providerId, providerType, pluginId }: ToolIconProps) => {
    const containerRef = useRef<HTMLDivElement>(null)
    const { data: buildInTools } = useQuery(
      consoleQuery.workspaces.current.tools.builtin.get.queryOptions({
        select: selectToolsWithProvider,
        enabled: !providerType || providerType === 'builtin' || providerType === 'plugin',
      }),
    )
    const { data: customTools } = useQuery(
      consoleQuery.workspaces.current.tools.api.get.queryOptions({
        select: selectToolsWithProvider,
        enabled: !providerType || providerType === 'api',
      }),
    )
    const { data: workflowTools } = useQuery(
      consoleQuery.workspaces.current.tools.workflow.get.queryOptions({
        select: selectToolsWithProvider,
        enabled: !providerType || providerType === 'workflow',
      }),
    )
    const { data: mcpTools } = useQuery(
      consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
        select: selectToolsWithProvider,
        enabled: !providerType || providerType === 'mcp',
      }),
    )
    const providers = getToolProviders(providerType, {
      buildInTools,
      customTools,
      workflowTools,
      mcpTools,
    })
    const isDataReady = providers !== undefined
    const currentProvider = findToolProvider(providers, {
      provider_id: providerId,
      provider_type: providerType,
      provider_name: providerName,
      plugin_id: pluginId,
    })

    const name = providerName.split('/')[1] ?? providerName
    const icon = useMemo(() => {
      if (!isDataReady) return undefined
      if (currentProvider) return currentProvider.icon
      const reference = providerId || providerName
      const isMarketplaceProvider =
        providerType === 'builtin' ||
        providerType === 'plugin' ||
        (!providerType && (pluginId || reference).includes('/'))
      if (!isMarketplaceProvider) return undefined
      const marketplaceId = (pluginId || correctToolProvider(reference))
        .split('/')
        .slice(0, 2)
        .join('/')
      return marketplaceId ? getMarketplacePluginIconUrl(marketplaceId) : undefined
    }, [currentProvider, isDataReady, pluginId, providerId, providerName, providerType])
    const status: Status = useMemo(() => {
      if (!isDataReady) return undefined
      if (!currentProvider) return 'not-installed'
      if (currentProvider.is_team_authorization === false) return 'not-authorized'
      return undefined
    }, [currentProvider, isDataReady])
    const indicator =
      status === 'not-installed' ? 'error' : status === 'not-authorized' ? 'warning' : undefined
    const notSuccess = (['not-installed', 'not-authorized'] as Array<Status>).includes(status)
    const { t } = useTranslation(['workflow'])
    const tooltip = useMemo(() => {
      if (!notSuccess) return undefined
      if (status === 'not-installed')
        return t(($) => $['nodes.agent.toolNotInstallTooltip'], { ns: 'workflow', tool: name })
      if (status === 'not-authorized')
        return t(($) => $['nodes.agent.toolNotAuthorizedTooltip'], {
          ns: 'workflow',
          tool: name,
        })
      throw new Error('Unknown status')
    }, [name, notSuccess, status, t])
    const iconNode = (
      <div className="relative" ref={containerRef}>
        <PluginIdentityIcon
          size={20}
          src={icon}
          darkSrc={currentProvider?.icon_dark}
          category={(providerType ?? currentProvider?.type) === 'mcp' ? 'mcp' : 'tool'}
          label={isDataReady ? name : undefined}
          className={cn(notSuccess && 'opacity-50')}
        />
        {indicator && <StatusDot status={indicator} className="absolute -inset-e-px -top-px" />}
        {tooltip && <span className="sr-only">{tooltip}</span>}
      </div>
    )

    if (!notSuccess || !tooltip) return iconNode

    return (
      <Tooltip>
        <TooltipTrigger render={iconNode} />
        <TooltipContent>{tooltip}</TooltipContent>
      </Tooltip>
    )
  },
)

ToolIcon.displayName = 'ToolIcon'
