'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { ReactNode } from 'react'
import type { ResourceMaintainerPermissionOptions } from '@/utils/permission'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { Navigate } from 'react-router'
import { BlankLoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import {
  workspacePermissionKeysAtom,
  workspacePermissionKeysLoadingAtom,
} from '@/context/permission-state'
import { currentWorkspaceAtom, currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { AppPlanLockedDetails } from '@/features/subscription-downgrade/app-plan-locked-details'
import {
  getQuotaLockedConsoleResourceDetails,
  isQuotaLockedConsoleResource,
  retryConsoleResourceDetail,
} from '@/features/subscription-downgrade/locked-resource-error'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { getRedirectionPath } from '@/utils/app-redirection'
import { getAppACLCapabilities } from '@/utils/permission'

type IAppDetailLayoutProps = {
  children: ReactNode
  appId: string
}

const appDetailPageTitle = (pathname: string, t: ReturnType<typeof useTranslation>['t']) => {
  if (pathname.endsWith('/workflow') || pathname.endsWith('/configuration'))
    return t(($) => $['appMenus.promptEng'], { ns: 'common' })
  if (pathname.endsWith('/access-point'))
    return t(($) => $['appMenus.accessPoint'], { ns: 'common' })
  if (pathname.endsWith('/deploy')) return t(($) => $['appMenus.deploy'], { ns: 'common' })
  if (pathname.endsWith('/evaluation')) return t(($) => $.title, { ns: 'evaluation' })
  if (pathname.endsWith('/logs')) return t(($) => $['appMenus.logs'], { ns: 'common' })
  if (pathname.endsWith('/annotations'))
    return t(($) => $['appMenus.annotations'], { ns: 'common' })
  if (pathname.endsWith('/overview')) return t(($) => $['appMenus.overview'], { ns: 'common' })
  if (pathname.endsWith('/access-config'))
    return t(($) => $['settings.resourceAccess'], { ns: 'navigation' })

  return t(($) => $['menus.appDetail'], { ns: 'navigation' })
}

const getAppDetailRedirectPath = (
  appDetail: AppDetailWithSite,
  pathname: string,
  permissionOptions: ResourceMaintainerPermissionOptions,
) => {
  if (appDetail.mode === 'agent' && pathname.endsWith('/access-point'))
    return appDetail.bound_agent_id ? `/agents/${appDetail.bound_agent_id}/access` : '/agents'

  const appACLCapabilities = getAppACLCapabilities(appDetail.permission_keys, permissionOptions)
  const isWorkflowApp = appDetail.mode === 'workflow' || appDetail.mode === 'advanced-chat'
  const isLayoutPath = pathname.endsWith('configuration') || pathname.endsWith('workflow')
  const isLogsPath = pathname.endsWith('logs')
  const isAnnotationsPath = pathname.endsWith('annotations')
  const isOverviewPath = pathname.endsWith('overview')
  const isAccessConfigPath = pathname.endsWith('access-config')
  const isAccessPointPath = pathname.endsWith('access-point')
  const isDeployPath = pathname.endsWith('deploy')
  const isEvaluationPath = pathname.endsWith('evaluation')
  if (
    (isLayoutPath && !appACLCapabilities.canAccessLayout) ||
    (isLogsPath && !appACLCapabilities.canAccessLogAndAnnotation) ||
    (isAnnotationsPath && !appACLCapabilities.canAccessLogAndAnnotation) ||
    (isOverviewPath && !appACLCapabilities.canMonitor) ||
    (isAccessConfigPath && (appDetail.mode === 'agent' || !appACLCapabilities.canAccessConfig)) ||
    (isAccessPointPath && !appACLCapabilities.canViewAccessPoint) ||
    (isEvaluationPath && (appDetail.mode !== 'workflow' || !appACLCapabilities.canViewLayout)) ||
    (isDeployPath && (!isWorkflowApp || !appACLCapabilities.canDeploy))
  )
    return getRedirectionPath(appDetail, permissionOptions)

  return undefined
}

const AppDetailLayout = (props: IAppDetailLayoutProps) => {
  const {
    children,
    appId, // get appId in path
  } = props
  const { t } = useTranslation(['common', 'navigation', 'evaluation'])
  const pathname = usePathname()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const isLoadingCurrentWorkspace = useAtomValue(currentWorkspaceLoadingAtom)
  const isLoadingWorkspacePermissionKeys = useAtomValue(workspacePermissionKeysLoadingAtom)
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const pageTitle = appDetailPageTitle(pathname, t)
  // Not useSuspenseQuery: a missing app has to stay a returned error so it can redirect to /apps.
  const { data: appDetail, error: appDetailError } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
      // A search navigation can start the request before the target route owns the denial.
      meta: { errorToast: false },
      staleTime: 0,
      retry: retryConsoleResourceDetail,
    }),
  )
  const isPermissionContextReady =
    !!currentWorkspace.id && !isLoadingCurrentWorkspace && !isLoadingWorkspacePermissionKeys
  const permissionOptions = {
    currentUserId,
    resourceMaintainer: appDetail?.maintainer,
    workspacePermissionKeys,
    isRbacEnabled,
  }
  const redirectPath =
    appDetail && isPermissionContextReady
      ? getAppDetailRedirectPath(appDetail, pathname, permissionOptions)
      : undefined
  const lockedResource = getQuotaLockedConsoleResourceDetails(appDetailError, 'app_disabled', appId)
  const resourceName = lockedResource?.name ?? appDetail?.name

  useDocumentTitle(
    `${pageTitle} · ${resourceName || t(($) => $['menus.appDetail'], { ns: 'navigation' })}`,
  )

  if (isQuotaLockedConsoleResource(appDetailError)) {
    const canExport =
      lockedResource?.can_export ??
      (appDetail &&
        isPermissionContextReady &&
        getAppACLCapabilities(appDetail.permission_keys, permissionOptions).canImportExportDSL)
    const resource = lockedResource ?? appDetail
    return (
      <AppPlanLockedDetails resource={resource} exportableApp={canExport ? resource : undefined} />
    )
  }
  if (appDetailError && !appDetail) {
    if (isNotFoundError(appDetailError)) return <Navigate to="/apps" replace />
    throw appDetailError
  }
  if (redirectPath) return <Navigate to={redirectPath} replace />

  const isWorkflowPage = pathname.endsWith('/workflow')
  const content =
    !appDetail || !isPermissionContextReady ? (
      <BlankLoadingPlaceholder
        className={cn(
          'min-w-0 grow',
          !isWorkflowPage && 'my-1 me-1 h-auto w-auto rounded-lg bg-components-panel-bg',
        )}
      />
    ) : (
      <div
        className={cn(
          'relative flex h-0 min-h-0 min-w-0 grow overflow-clip',
          !isWorkflowPage && 'pe-1 pt-1 pb-1',
        )}
      >
        <div
          className={cn(
            'min-w-0 grow overflow-clip bg-components-panel-bg',
            !isWorkflowPage && 'rounded-lg shadow-xs shadow-shadow-shadow-3',
          )}
        >
          {children}
        </div>
      </div>
    )

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-clip bg-background-body">
      {content}
    </div>
  )
}
export default memo(AppDetailLayout)
