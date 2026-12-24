import type { PrefetchQuery } from '@/service/prefetch-query'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { Fragment, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocation } from 'react-router'
import { useLocale } from '#i18n'
import { getAppIdFromPathname } from '@/app/components/app/app-detail-route'
import {
  getInitialChatLogListQueryOptions,
  getInitialCompletionLogListQueryOptions,
} from '@/app/components/app/log/list-query'
import { getInitialOverviewPeriodQuery } from '@/app/components/app/overview/app-chart-utils'
import { getOverviewChartQueryOptions } from '@/app/components/app/overview/chart-queries'
import { getInitialWorkflowLogListQueryOptions } from '@/app/components/app/workflow-log/list-query'
import { isWorkflowAppMode, supportsAppDeploy } from '@/app/components/apps/app-type'
import { selectEvaluationEntryVisible } from '@/app/components/evaluation/entry'
import { APP_PAGE_LIMIT } from '@/config'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { getCloudSandboxPlanState } from '@/features/logs/filters/cloud-sandbox-retention'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useDisplayTimezone } from '@/hooks/use-display-timezone'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import { getAppACLCapabilities } from '@/utils/permission'
import { AppInfoView } from './app-info'
import { AppInfoHeader } from './app-info/app-info-header'
import { getAppModeLabel } from './app-info/app-mode-labels'
import NavLink from './nav-link'
import { NavLinkSkeleton } from './nav-link/skeleton'

type AppDetailTabId =
  | 'promptEng'
  | 'evaluation'
  | 'accessPoint'
  | 'deploy'
  | 'logs'
  | 'annotations'
  | 'overview'
  | 'accessConfig'

type AppDetailNavItem = {
  id: AppDetailTabId
  name: string
  href: string
  icon: string
  selectedIcon: string
  disabled?: boolean
  disabledReason?: string
}

const isLogsNavItem = (item: AppDetailNavItem) => item.href.endsWith('/logs')
const isAnnotationsNavItem = (item: AppDetailNavItem) => item.href.endsWith('/annotations')

const renderNavDivider = (key: string, expand: boolean) => (
  <div key={key} className={cn(expand ? 'px-3 py-0.5' : 'px-1 py-0.5')}>
    <Separator
      orientation="horizontal"
      variant={expand ? 'gradient' : 'solid'}
      className={cn('my-0', expand ? 'from-divider-subtle' : 'bg-divider-subtle')}
    />
  </div>
)

type AppDetailSectionProps = {
  expand?: boolean
}

const AppDetailSection = ({ expand = true }: AppDetailSectionProps) => {
  const { pathname } = useLocation()
  const appId = getAppIdFromPathname(pathname)
  if (!appId) return null
  return <AppDetailContent key={appId} appId={appId} expand={expand} />
}

function AppDetailNavLink({
  item,
  expand,
  pathname,
  getTabQueries,
}: {
  item: AppDetailNavItem
  expand: boolean
  pathname: string
  getTabQueries: (tabId: AppDetailTabId) => PrefetchQuery[]
}) {
  const intentHandlers = usePrefetchOnIntent({
    href: item.href,
    enabled: !item.disabled && pathname !== item.href,
    getQueries: () => getTabQueries(item.id),
  })

  return (
    <NavLink
      mode={expand ? 'expand' : 'collapse'}
      iconMap={{ selected: item.selectedIcon, normal: item.icon }}
      name={item.name}
      href={item.href}
      disabled={item.disabled}
      disabledReason={item.disabledReason}
      pathname={pathname}
      {...intentHandlers}
    />
  )
}

function AppDetailContent({ appId, expand }: { appId: string; expand: boolean }) {
  const { t } = useTranslation(['app', 'common', 'navigation', 'evaluation'])
  const locale = useLocale()
  const { pathname } = useLocation()
  const queryClient = useQueryClient()
  const [detailQuery, featuresQuery, profileQuery] = useQueries({
    queries: [
      consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
      systemFeaturesQueryOptions(),
      userProfileQueryOptions(),
    ],
  })
  const systemFeatures = featuresQuery.data
  const { data: workspaceFeatures } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => ({
        isEvaluationVisible: selectEvaluationEntryVisible(features),
        evaluationEnabled: features.evaluation_enabled,
        subscriptionPlan: features.billing?.subscription?.plan,
      }),
    }),
  )
  const isEvaluationVisible = workspaceFeatures?.isEvaluationVisible ?? false
  const currentUserId = profileQuery.data?.profile.id
  const userTimezone = useDisplayTimezone()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isRbacEnabled = systemFeatures?.rbac_enabled
  const appDetail = detailQuery.data

  const appACLCapabilities = useMemo(() => {
    if (!appDetail || !currentUserId) return null

    return getAppACLCapabilities(appDetail.permission_keys, {
      currentUserId,
      resourceMaintainer: appDetail.maintainer,
      workspacePermissionKeys,
      isRbacEnabled,
    })
  }, [appDetail, currentUserId, isRbacEnabled, workspacePermissionKeys])

  const supportsEnvironments =
    !!appDetail && supportsAppDeploy(appDetail.mode, systemFeatures?.enable_app_deploy)
  const canAccessDeploy = supportsEnvironments && appACLCapabilities?.canDeploy

  const navigation = useMemo<AppDetailNavItem[]>(() => {
    if (!appDetail || !systemFeatures || !appACLCapabilities) return []

    const resolvedAppId = appDetail.id
    const isWorkflowApp = isWorkflowAppMode(appDetail.mode)
    const supportsAnnotations = appDetail.mode !== 'workflow' && appDetail.mode !== 'completion'
    const supportsResourceAccess = appDetail.mode !== 'agent'

    return [
      ...(appACLCapabilities.canAccessLayout
        ? [
            {
              id: 'promptEng' as const,
              name: t(($) => $['appMenus.promptEng'], { ns: 'common' }),
              href: `/app/${resolvedAppId}/${isWorkflowApp ? 'workflow' : 'configuration'}`,
              icon: 'i-ri-terminal-window-line',
              selectedIcon: 'i-ri-terminal-window-fill',
            },
          ]
        : []),
      ...(appDetail.mode === 'workflow' && appACLCapabilities.canViewLayout && isEvaluationVisible
        ? [
            {
              id: 'evaluation' as const,
              name: t(($) => $.title, { ns: 'evaluation' }),
              href: `/app/${resolvedAppId}/evaluation`,
              icon: 'i-ri-flask-line',
              selectedIcon: 'i-ri-flask-fill',
            },
          ]
        : []),
      ...(appACLCapabilities.canViewAccessPoint
        ? [
            {
              id: 'accessPoint' as const,
              name: t(($) => $['appMenus.accessPoint'], { ns: 'common' }),
              href: `/app/${resolvedAppId}/access-point`,
              icon: 'i-custom-vender-agent-v2-access-point',
              selectedIcon: 'i-custom-vender-agent-v2-access-point',
            },
          ]
        : []),
      ...(canAccessDeploy
        ? [
            {
              id: 'deploy' as const,
              name: t(($) => $['appMenus.deploy'], { ns: 'common' }),
              href: `/app/${resolvedAppId}/deploy`,
              icon: 'i-ri-instance-line',
              selectedIcon: 'i-ri-instance-fill',
            },
          ]
        : []),
      ...(appACLCapabilities.canAccessLogAndAnnotation
        ? [
            {
              id: 'logs' as const,
              name: t(($) => $['appMenus.logs'], { ns: 'common' }),
              href: `/app/${resolvedAppId}/logs`,
              icon: 'i-ri-file-list-3-line',
              selectedIcon: 'i-ri-file-list-3-fill',
            },
          ]
        : []),
      ...(appACLCapabilities.canAccessLogAndAnnotation && supportsAnnotations
        ? [
            {
              id: 'annotations' as const,
              name: t(($) => $['appMenus.annotations'], { ns: 'common' }),
              href: `/app/${resolvedAppId}/annotations`,
              icon: 'i-custom-vender-line-general-annotations size-4',
              selectedIcon: 'i-custom-vender-line-general-annotations size-4',
            },
          ]
        : []),
      ...(appACLCapabilities.canMonitor
        ? [
            {
              id: 'overview' as const,
              name: t(($) => $['appMenus.overview'], { ns: 'common' }),
              href: `/app/${resolvedAppId}/overview`,
              icon: 'i-ri-dashboard-2-line',
              selectedIcon: 'i-ri-dashboard-2-fill',
            },
          ]
        : []),
      ...(supportsResourceAccess && appACLCapabilities.canAccessConfig
        ? [
            {
              id: 'accessConfig' as const,
              name: t(($) => $['settings.resourceAccess'], { ns: 'navigation' }),
              href: `/app/${resolvedAppId}/access-config`,
              icon: 'i-ri-lock-2-line',
              selectedIcon: 'i-ri-lock-2-fill',
            },
          ]
        : []),
    ]
  }, [appACLCapabilities, appDetail, canAccessDeploy, isEvaluationVisible, systemFeatures, t])

  const getTabQueries = (tabId: AppDetailTabId): PrefetchQuery[] => {
    if (!appDetail || !systemFeatures || !appACLCapabilities) return []

    const resolvedAppId = appDetail.id
    const input = { params: { app_id: resolvedAppId } }
    const isWorkflowApp = isWorkflowAppMode(appDetail.mode)
    const planState = getCloudSandboxPlanState(
      systemFeatures.deployment_edition,
      workspaceFeatures?.subscriptionPlan,
    )
    const { deploymentService } = consoleQuery.enterprise.appDeploy

    switch (tabId) {
      case 'promptEng':
        if (!appACLCapabilities.canAccessLayout) return []
        return isWorkflowApp
          ? [appWorkflowQueryOptions(resolvedAppId)]
          : [consoleQuery.files.upload.get.queryOptions()]
      case 'evaluation':
        return appDetail.mode === 'workflow' &&
          appACLCapabilities.canViewLayout &&
          workspaceFeatures?.evaluationEnabled
          ? [appWorkflowQueryOptions(resolvedAppId)]
          : []
      case 'accessPoint': {
        if (!appACLCapabilities.canViewAccessPoint) return []
        const workspaceSummary = queryClient.getQueryData(
          consoleQuery.workspaces.current.summary.get.queryKey(),
        )
        const canReadWorkflow =
          appACLCapabilities.canViewLayout &&
          (systemFeatures.rbac_enabled ||
            (workspaceSummary !== undefined &&
              ['owner', 'admin', 'editor'].includes(workspaceSummary.role)))
        return [
          consoleQuery.apps.byAppId.server.get.queryOptions({ input }),
          ...(supportsEnvironments
            ? [deploymentService.listAppEnvironments.queryOptions({ input })]
            : []),
          ...(isWorkflowApp && canReadWorkflow ? [appWorkflowQueryOptions(resolvedAppId)] : []),
          ...(appDetail.mode === 'workflow'
            ? [consoleQuery.apps.byAppId.triggers.get.queryOptions({ input })]
            : []),
        ]
      }
      case 'deploy':
        if (!canAccessDeploy) return []
        return [
          appWorkflowQueryOptions(resolvedAppId),
          deploymentService.listAppEnvironments.queryOptions({ input }),
          deploymentService.listEnvironmentDeployments.queryOptions({ input }),
        ]
      case 'logs': {
        if (!appACLCapabilities.canAccessLogAndAnnotation || !userTimezone) return []
        const logParams = { appId: resolvedAppId, timezone: userTimezone, planState }
        if (appDetail.mode === 'workflow') return [getInitialWorkflowLogListQueryOptions(logParams)]
        return [
          appDetail.mode === 'completion'
            ? getInitialCompletionLogListQueryOptions(logParams)
            : getInitialChatLogListQueryOptions(logParams),
          consoleQuery.apps.byAppId.annotations.count.get.queryOptions({ input }),
        ]
      }
      case 'annotations': {
        const supportsAnnotations = appDetail.mode !== 'workflow' && appDetail.mode !== 'completion'
        if (!appACLCapabilities.canAccessLogAndAnnotation || !supportsAnnotations) return []
        return [
          consoleQuery.apps.byAppId.annotations.get.queryOptions({
            input: { ...input, query: { page: 1, limit: APP_PAGE_LIMIT, keyword: '' } },
          }),
          consoleQuery.apps.byAppId.annotationSetting.get.queryOptions({ input }),
        ]
      }
      case 'overview':
        if (!appACLCapabilities.canMonitor) return []
        return [
          ...getOverviewChartQueryOptions(
            resolvedAppId,
            appDetail.mode,
            getInitialOverviewPeriodQuery(systemFeatures.deployment_edition),
          ),
          ...(appACLCapabilities.canConfigureTracing
            ? [consoleQuery.apps.byAppId.trace.get.queryOptions({ input })]
            : []),
        ]
      case 'accessConfig': {
        if (appDetail.mode === 'agent' || !appACLCapabilities.canAccessConfig) return []
        const { accessPolicy, whitelist, whitelistConfig } =
          consoleQuery.workspaces.current.rbac.apps.byAppId
        return [
          accessPolicy.get.queryOptions({
            input: { ...input, query: { language: getAccessControlTemplateLanguage(locale) } },
          }),
          whitelist.get.queryOptions({ input }),
          whitelistConfig.get.queryOptions({ input }),
        ]
      }
    }
  }

  const failedQuery = [detailQuery, featuresQuery, profileQuery].find(
    (query) => query.isError && !query.data,
  )
  const appTitle = appDetail?.name ?? t(($) => $['menus.appDetail'], { ns: 'navigation' })

  const isNavigationPending = !appACLCapabilities && !failedQuery
  const hasLogsNavigation = navigation.some(isLogsNavItem)
  const hasAnnotationsNavigation = navigation.some(isAnnotationsNavItem)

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
      <div className={cn('px-1 py-2', expand && '-mx-2')}>
        {appDetail && systemFeatures && currentUserId ? (
          <AppInfoView appDetail={appDetail} expand={expand} />
        ) : (
          <AppInfoHeader
            expand={expand}
            appName={appTitle}
            modeLabel={
              appDetail ? getAppModeLabel(appDetail.mode, t, appDetail.workflow_kind) : undefined
            }
            operationGroups={[]}
            icon={appDetail}
          />
        )}
      </div>
      {failedQuery && (
        <div role="alert" className="flex flex-col gap-2 px-1 py-2">
          {expand && (
            <p className="system-xs-regular text-text-tertiary">
              {t(($) => $['errorBoundary.message'], { ns: 'common' })}
            </p>
          )}
          <Button variant="secondary" onClick={() => void failedQuery.refetch()}>
            {t(($) => $['errorBoundary.tryAgain'], { ns: 'common' })}
          </Button>
        </div>
      )}
      <nav
        aria-label={appTitle}
        aria-busy={isNavigationPending}
        className={cn('flex flex-col gap-y-0.5 py-1', expand ? 'px-1' : 'px-3')}
      >
        {isNavigationPending && <NavLinkSkeleton expand={expand} />}
        {navigation.map((item) => {
          const shouldRenderDividerBefore =
            isLogsNavItem(item) || (!hasLogsNavigation && isAnnotationsNavItem(item))
          const shouldRenderDividerAfter = hasAnnotationsNavigation
            ? isAnnotationsNavItem(item)
            : isLogsNavItem(item)

          return (
            <Fragment key={item.href}>
              {shouldRenderDividerBefore && renderNavDivider(`${item.href}-before`, expand)}
              <AppDetailNavLink
                item={item}
                expand={expand}
                pathname={pathname}
                getTabQueries={getTabQueries}
              />
              {shouldRenderDividerAfter && renderNavDivider(`${item.href}-after`, expand)}
            </Fragment>
          )
        })}
      </nav>
    </div>
  )
}

export default AppDetailSection
