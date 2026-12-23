'use client'

import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { skipToken, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import NavLink from '@/app/components/app-sidebar/nav-link'
import AppIcon from '@/app/components/base/app-icon'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { DetailSidebarTop } from '@/app/components/detail-sidebar/top'
import { currentWorkspaceAtom, currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { ExternalAgentManageMenu } from './manage-menu'
import { toExternalAgentListItem } from './model'
import { ExternalAgentRequestState } from './request-state'
import { getExternalAgentMonitoringPath, getExternalAgentOverviewPath } from './routes'

function ExternalAgentTop({ expand, onToggle }: { expand: boolean; onToggle: () => void }) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <DetailSidebarTop
      expand={expand}
      onToggle={onToggle}
      returnHref="/agents?agent_type=external"
      returnLabel={t(($) => $['roster.title'])}
    />
  )
}

function ExternalAgentSection({ agentId, expand }: { agentId: string; expand: boolean }) {
  const { t } = useTranslation(['agentRoster'])
  const workspace = useAtomValue(currentWorkspaceAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const canRead = !workspaceLoading && ['owner', 'admin', 'editor'].includes(workspace.role)
  const detail = useQuery(
    consoleQuery.externalAgents.byAgentId.get.queryOptions({
      input: canRead ? { params: { agent_id: agentId } } : skipToken,
    }),
  )
  const pathname = usePathname()
  const status = getHttpErrorStatus(detail.error)
  const unavailable = status === 403 || status === 404 || status === 410
  const agent =
    canRead && !unavailable && detail.data ? toExternalAgentListItem(detail.data.asset) : undefined

  return (
    <div className="flex min-h-0 flex-1 flex-col pb-2">
      {agent && (
        <div
          className={cn(
            'flex h-15 shrink-0 items-center gap-2 px-3 py-3',
            !expand && 'justify-center px-2',
          )}
        >
          <AppIcon
            size="medium"
            shape="circle"
            icon={agent.icon}
            fallback={{
              content: '🔗',
              background: 'var(--color-components-icon-bg-midnight-soft)',
            }}
          />
          <div className={cn('relative min-w-0 flex-1 pe-6', !expand && 'hidden')}>
            <div className="truncate system-md-semibold text-text-secondary">{agent.name}</div>
            <div className="mt-0.5 system-2xs-medium-uppercase text-text-tertiary">
              {t(($) => $['external.overview.type'])}
            </div>
            <div className="absolute inset-e-0 -top-1">
              <ExternalAgentManageMenu agent={agent} compact />
            </div>
          </div>
        </div>
      )}
      {canRead &&
        !agent &&
        (detail.isPending ? (
          <LoadingPlaceholder className="h-15 shrink-0" />
        ) : (
          expand && (
            <ExternalAgentRequestState
              error={detail.error}
              retry={() => void detail.refetch()}
              retrying={detail.isFetching}
            />
          )
        ))}
      <div className={cn('py-0.5', expand ? 'px-5' : 'px-3')}>
        <Separator
          decorative
          orientation="horizontal"
          variant={expand ? 'gradient' : 'solid'}
          className={cn('my-0', expand ? 'from-divider-subtle' : 'bg-divider-subtle')}
        />
      </div>
      <nav
        aria-label={t(($) => $['roster.tabs.external'])}
        className="flex flex-col gap-y-0.5 px-3 py-2"
      >
        {canRead && (
          <NavLink
            name={t(($) => $['external.overview.title'])}
            href={getExternalAgentOverviewPath(agentId)}
            pathname={pathname}
            mode={expand ? 'expand' : 'collapse'}
            iconMap={{ selected: 'i-ri-function-line', normal: 'i-ri-function-line' }}
          />
        )}
        <NavLink
          name={t(($) => $['external.overview.monitoring'])}
          href={getExternalAgentMonitoringPath(agentId)}
          pathname={pathname}
          mode={expand ? 'expand' : 'collapse'}
          iconMap={{ selected: 'i-ri-equalizer-2-line', normal: 'i-ri-equalizer-2-line' }}
        />
      </nav>
    </div>
  )
}

export function ExternalAgentDetailSidebar({ agentId }: { agentId: string }) {
  return (
    <DetailSidebarFrame
      renderTop={({ expand, onToggle }) => <ExternalAgentTop expand={expand} onToggle={onToggle} />}
      renderSection={({ expand }) => <ExternalAgentSection agentId={agentId} expand={expand} />}
    />
  )
}
