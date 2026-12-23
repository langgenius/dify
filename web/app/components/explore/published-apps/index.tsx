'use client'

import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useQueryState, useQueryStates } from 'nuqs'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { APP_LIST_GRID_CLASS_NAME } from '@/app/components/apps/constants'
import AppUnavailable from '@/app/components/base/app-unavailable'
import InstalledAppDialogContent from '@/app/components/explore/installed-app/dialog'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { AppPlanLockDialog } from '@/features/subscription-downgrade/app-plan-lock-dialog'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { hasPermission } from '@/utils/permission'
import PublishedAppCard, { PublishedAppCardSkeleton } from './app-card'
import { publishedAppsInfiniteOptions, publishedAppsQueryParsers } from './queries'
import PublishedAppsToolbar from './toolbar'

function PublishedAppsList() {
  const { t } = useTranslation(['common', 'navigation'])
  const [view, setView] = useQueryState('view', publishedAppsQueryParsers.view)
  const [filters, setFilters] = useQueryStates({
    category: publishedAppsQueryParsers.category,
    sort_by: publishedAppsQueryParsers.sort_by,
  })
  const { category, sort_by: sortBy } = filters
  const [dialog] = useState(() => createDialogHandle<string>())
  const [planLockDialog] = useState(() => createDialogHandle())
  const isWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const edition = useAtomValue(deploymentEditionAtom)
  const list = useInfiniteQuery(publishedAppsInfiniteOptions({ category, sortBy }))
  const { hasNextPage, isFetching, isError, fetchNextPage } = list
  useEffect(() => {
    if (hasNextPage && !isFetching && !isError) void fetchNextPage().catch(() => {})
  }, [hasNextPage, isFetching, isError, fetchNextPage])
  const apps = list.data?.pages.flatMap((page) => page.installed_apps) ?? []
  const visibleApps = view === 'starred' ? apps.filter((app) => app.is_pinned) : apps
  const loading = list.isPending || (list.hasNextPage && !list.isError)

  return (
    <div className="h-full overflow-y-auto bg-background-body pb-8">
      <header className="space-y-1 px-8 py-4">
        <h1 className="title-3xl-semi-bold text-text-primary">
          {t(($) => $['mainNav.publishedApps'], { ns: 'navigation' })}
        </h1>
        <p className="body-sm-regular text-text-secondary">
          {t(($) => $['mainNav.publishedAppsDescription'], { ns: 'navigation' })}
        </p>
      </header>
      <PublishedAppsToolbar
        view={view}
        category={category}
        sortBy={sortBy}
        onCategoryChange={(next) => {
          void setFilters({ category: next })
        }}
        onSortChange={(next) => {
          void setFilters({ sort_by: next })
        }}
        onViewChange={(next) => {
          void setView(next)
        }}
      />
      {loading ? (
        <div
          role="status"
          aria-label={t(($) => $.loading, { ns: 'common' })}
          className={APP_LIST_GRID_CLASS_NAME}
        >
          {Array.from({ length: 4 }, (_, index) => (
            <PublishedAppCardSkeleton key={index} />
          ))}
        </div>
      ) : visibleApps.length ? (
        <ul className={APP_LIST_GRID_CLASS_NAME}>
          {visibleApps.map((app) => (
            <PublishedAppCard
              key={app.id}
              app={app}
              dialog={dialog}
              planLockDialog={planLockDialog}
            />
          ))}
        </ul>
      ) : !list.isError ? (
        <p role="status" className="px-8 py-8 text-center system-sm-regular text-text-tertiary">
          {t(($) => $['mainNav.webApps.noResults'], { ns: 'navigation' })}
        </p>
      ) : null}
      <Dialog handle={dialog}>
        {({ payload }) => (payload ? <InstalledAppDialogContent appId={payload} /> : null)}
      </Dialog>
      <AppPlanLockDialog
        handle={planLockDialog}
        canUpgrade={edition === 'CLOUD' && isWorkspaceManager}
      />
    </div>
  )
}

export default function PublishedApps() {
  const keys = useAtomValue(workspacePermissionKeysAtom)
  if (!hasPermission(keys, 'app_library.access')) return <AppUnavailable code={403} />
  return <PublishedAppsList />
}
