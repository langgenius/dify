import type { AgentDetailSectionKey } from './section'
import type { PrefetchQuery } from '@/service/prefetch-query'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router'
import { useLocale } from '#i18n'
import NavLink from '@/app/components/app-sidebar/nav-link'
import { NavLinkSkeleton } from '@/app/components/app-sidebar/nav-link/skeleton'
import AppIcon from '@/app/components/base/app-icon'
import { DetailSidebarTop } from '@/app/components/detail-sidebar/top'
import { selectEvaluationEntryVisible } from '@/app/components/evaluation/entry'
import { getAgentSectionAccess } from '@/features/agent-v2/acl'
import { useAgentPermissions } from '@/features/agent-v2/permissions'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { findCachedRosterAgent } from './cached-agent'
import { getAgentDetailPath, getAgentIdFromPathname } from './routes'
import { AgentDetailSidebarActions } from './sidebar-actions'

type AgentDetailTopProps = {
  expand: boolean
  onToggle: () => void
}

type AgentDetailSectionProps = {
  expand?: boolean
}

type AgentDetailNavItem = {
  section: AgentDetailSectionKey
  labelKey: `agentDetail.sections.${AgentDetailSectionKey}`
  href: string
  icon: string
  activeIcon: string
}
const getAgentDetailNavigation = (agentId: string): AgentDetailNavItem[] => [
  {
    section: 'configure',
    labelKey: 'agentDetail.sections.configure',
    href: getAgentDetailPath(agentId, 'configure'),
    icon: 'i-custom-vender-agent-v2-configure',
    activeIcon: 'i-custom-vender-agent-v2-configure-active',
  },
  {
    section: 'evaluation',
    labelKey: 'agentDetail.sections.evaluation',
    href: getAgentDetailPath(agentId, 'evaluation'),
    icon: 'i-ri-flask-line',
    activeIcon: 'i-ri-flask-fill',
  },
  {
    section: 'access',
    labelKey: 'agentDetail.sections.access',
    href: getAgentDetailPath(agentId, 'access'),
    icon: 'i-custom-vender-agent-v2-access-point',
    activeIcon: 'i-custom-vender-agent-v2-access-point',
  },
  {
    section: 'logs',
    labelKey: 'agentDetail.sections.logs',
    href: getAgentDetailPath(agentId, 'logs'),
    icon: 'i-ri-file-list-3-line',
    activeIcon: 'i-ri-file-list-3-fill',
  },
  {
    section: 'monitoring',
    labelKey: 'agentDetail.sections.monitoring',
    href: getAgentDetailPath(agentId, 'monitoring'),
    icon: 'i-ri-dashboard-2-line',
    activeIcon: 'i-ri-dashboard-2-fill',
  },
  {
    section: 'access-config',
    labelKey: 'agentDetail.sections.access-config',
    href: getAgentDetailPath(agentId, 'access-config'),
    icon: 'i-ri-shield-user-line',
    activeIcon: 'i-ri-shield-user-line',
  },
]

function AgentDetailNavLink({
  item,
  expand,
  pathname,
  name,
  getSectionQueries,
}: {
  item: AgentDetailNavItem
  expand: boolean
  pathname: string
  name: string
  getSectionQueries: (section: AgentDetailSectionKey) => PrefetchQuery[]
}) {
  const intentHandlers = usePrefetchOnIntent({
    href: item.href,
    enabled: pathname !== item.href,
    getQueries: () => getSectionQueries(item.section),
  })

  return (
    <NavLink
      mode={expand ? 'expand' : 'collapse'}
      iconMap={{ selected: item.activeIcon, normal: item.icon }}
      name={name}
      href={item.href}
      pathname={pathname}
      {...intentHandlers}
    />
  )
}

export function AgentDetailTop({ expand, onToggle }: AgentDetailTopProps) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <DetailSidebarTop
      expand={expand}
      onToggle={onToggle}
      returnHref="/agents"
      returnLabel={t(($) => $['roster.title'])}
    />
  )
}

export function AgentDetailSection({ expand = true }: AgentDetailSectionProps) {
  const { t } = useTranslation(['agentV2'])
  const locale = useLocale()
  const { pathname } = useLocation()
  const queryClient = useQueryClient()
  const agentId = getAgentIdFromPathname(pathname)
  const { agentQuery, ...capabilities } = useAgentPermissions(agentId)
  const { data: isEvaluationVisible = false } = useQuery(
    consoleQuery.features.get.queryOptions({ select: selectEvaluationEntryVisible }),
  )

  if (!agentId) return null

  const agent = agentQuery.data
  // Display-only identity fallback from the roster cache; permissions and actions stay gated on `agent`.
  const displayAgent =
    agent ?? (agentQuery.isPending ? findCachedRosterAgent(queryClient, agentId) : undefined)
  const showIdentitySkeleton = agentQuery.isPending && !displayAgent
  const sectionAccess = getAgentSectionAccess(capabilities)
  const navigation = getAgentDetailNavigation(agentId).filter(
    (item) => (item.section !== 'evaluation' || isEvaluationVisible) && sectionAccess[item.section],
  )
  const getSectionQueries = (section: AgentDetailSectionKey): PrefetchQuery[] => {
    const input = { params: { agent_id: agentId } }
    switch (section) {
      case 'configure':
        return [consoleQuery.agent.byAgentId.composer.get.queryOptions({ input })]
      case 'access':
        return [
          consoleQuery.agent.byAgentId.apiAccess.get.queryOptions({ input }),
          consoleQuery.agent.byAgentId.referencingWorkflows.get.queryOptions({ input }),
        ]
      case 'logs':
        return [consoleQuery.agent.byAgentId.logSources.get.queryOptions({ input })]
      case 'monitoring':
        return capabilities.canManageLogs
          ? [consoleQuery.agent.byAgentId.logSources.get.queryOptions({ input })]
          : []
      case 'access-config': {
        const resource = consoleQuery.workspaces.current.rbac.agents.byAgentId
        const language = getAccessControlTemplateLanguage(locale)
        return [
          resource.accessPolicy.get.queryOptions({ input: { ...input, query: { language } } }),
          resource.whitelist.get.queryOptions({ input }),
          resource.whitelistConfig.get.queryOptions({ input }),
        ]
      }
      case 'evaluation':
        return []
    }
  }

  return (
    <div className={cn('flex min-h-0 flex-1 flex-col', expand ? 'px-2 pb-2' : 'pb-2')}>
      {!expand && (
        <div className="flex w-full shrink-0 justify-center px-3.5 pt-0.5 pb-0.75">
          <Separator
            decorative
            orientation="horizontal"
            variant="solid"
            className="my-0 w-6.75 bg-divider-subtle"
          />
        </div>
      )}
      <div className={cn('py-2', expand && '-mx-1')}>
        <div
          className={cn(
            'flex h-13 items-center rounded-xl py-1.5 ps-1.5 pe-2',
            !expand && 'justify-center',
          )}
        >
          <div className={cn('shrink-0', expand && 'me-2')}>
            {showIdentitySkeleton ? (
              <Skeleton className="size-10 rounded-full" />
            ) : (
              <span aria-hidden>
                <AppIcon size="large" shape="circle" icon={displayAgent} />
              </span>
            )}
          </div>
          <div
            className={cn(
              'relative flex h-10 min-w-0 flex-1 flex-col justify-center gap-0.5 pe-7',
              !expand && 'hidden',
            )}
          >
            {showIdentitySkeleton ? (
              <SkeletonText className="w-28 system-md-semibold" />
            ) : (
              <>
                <div
                  className="truncate system-md-semibold text-text-secondary"
                  title={displayAgent?.name ?? t(($) => $['agentDetail.title'])}
                >
                  {displayAgent?.name ?? t(($) => $['agentDetail.title'])}
                </div>
                {displayAgent?.role?.trim() && (
                  <div className="truncate system-xs-regular text-text-tertiary">
                    {displayAgent.role}
                  </div>
                )}
              </>
            )}
            {agent && expand && (
              <div className="absolute inset-e-0 -top-px">
                <AgentDetailSidebarActions agent={agent} />
              </div>
            )}
          </div>
        </div>
      </div>
      <div className={cn(expand ? 'px-3 py-0.5' : 'px-1 py-0.5')}>
        <Separator
          decorative
          orientation="horizontal"
          variant={expand ? 'gradient' : 'solid'}
          className={cn('my-0', expand ? 'from-divider-subtle' : 'bg-divider-subtle')}
        />
      </div>
      <nav
        className={cn('flex flex-col gap-y-0.5 py-2', expand ? 'px-1' : 'px-3')}
        aria-label={t(($) => $['agentDetail.navigationLabel'])}
        aria-busy={agentQuery.isPending || undefined}
      >
        {agentQuery.isPending && <NavLinkSkeleton expand={expand} />}
        {navigation.map((item) => (
          <AgentDetailNavLink
            key={item.href}
            item={item}
            expand={expand}
            pathname={pathname}
            name={t(($) => $[item.labelKey])}
            getSectionQueries={getSectionQueries}
          />
        ))}
      </nav>
    </div>
  )
}
