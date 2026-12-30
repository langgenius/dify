'use client'

import { skipToken, useQuery } from '@tanstack/react-query'
import { getAppIdFromPathname } from '@/app/components/app/app-detail-route'
import { DetailSidebarFrame } from '@/app/components/detail-sidebar'
import { isQuotaLockedConsoleResource } from '@/features/subscription-downgrade/locked-resource-error'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import AppDetailSection from './app-detail-section'
import { AppDetailTop } from './app-detail-top'

export function AppDetailSidebar() {
  const appId = getAppIdFromPathname(usePathname())
  const { data: appDetail, error } = useQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: appId ? { params: { app_id: appId } } : skipToken,
      enabled: false,
      meta: { errorToast: false },
    }),
  )
  if (!appDetail || isQuotaLockedConsoleResource(error)) return null

  return (
    <DetailSidebarFrame
      renderTop={({ expand, onToggle }) => <AppDetailTop expand={expand} onToggle={onToggle} />}
      renderSection={({ expand }) => <AppDetailSection expand={expand} />}
    />
  )
}
