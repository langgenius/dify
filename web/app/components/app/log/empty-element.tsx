'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import { skipToken, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo } from 'react'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { LogEmptyState } from '@/features/logs/log-empty-state'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { AccessMode } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { getAppACLCapabilities } from '@/utils/permission'
import { getBuiltInAccessUrls, isAdvancedApp } from '../access-point/shared/utils'

const EmptyElement = ({ appDetail }: { appDetail: AppDetailWithSite }) => {
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { canViewAccessPoint, canViewLayout } = getAppACLCapabilities(appDetail.permission_keys, {
    currentUserId,
    resourceMaintainer: appDetail.maintainer,
    workspacePermissionKeys,
    isRbacEnabled: systemFeatures.rbac_enabled,
  })
  const published = isAdvancedApp(appDetail)
    ? appDetail.workflow?.id
    : appDetail.model_config?.updated_at
  const webAppUrl =
    canViewAccessPoint && published && appDetail.enable_site
      ? getBuiltInAccessUrls(appDetail).webApp
      : undefined
  const { mode } = appDetail
  const isWorkflow = mode === 'workflow'
  const canReadTriggers = !systemFeatures.rbac_enabled || canViewLayout
  const triggers = useQuery(
    consoleQuery.apps.byAppId.triggers.get.queryOptions({
      input:
        webAppUrl && isWorkflow && canReadTriggers
          ? { params: { app_id: appDetail.id } }
          : skipToken,
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const needsAuth =
    systemFeatures.webapp_auth.enabled && appDetail.access_mode !== AccessMode.EXTERNAL_MEMBERS
  const access = useQuery(
    consoleQuery.enterprise.webAppAuth.isUserAllowedToAccessWebApp.queryOptions({
      input:
        webAppUrl && needsAuth && appDetail.access_mode !== null
          ? { query: { appId: appDetail.id } }
          : skipToken,
      retry: false,
      meta: { errorToast: false },
    }),
  )
  const canRun = !isWorkflow || (triggers.isSuccess && triggers.data.data.length === 0)
  const canOpen = !needsAuth || (access.isSuccess && access.data.result)

  return (
    <LogEmptyState
      kind={isWorkflow || mode === 'completion' ? mode : 'chat'}
      webAppUrl={canRun && canOpen ? webAppUrl : undefined}
      accessUrl={canViewAccessPoint ? `/app/${appDetail.id}/access-point` : undefined}
    />
  )
}

export default memo(EmptyElement)
