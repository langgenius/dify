import type { AppPagination, AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { RecommendedAppResponse } from '@dify/contracts/api/console/explore/types.gen'
import type { GetSystemFeaturesResponse } from '@dify/contracts/api/console/system-features/types.gen'
import type { RefObject } from 'react'
import type { AppListDialogHandles } from './app-list-dialogs'
import type { AppListQuery } from './queries'
import {
  AlertDialog,
  AlertDialogContent,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import {
  useIsMutating,
  useMutation,
  usePrefetchQuery,
  useQuery,
  useSuspenseInfiniteQuery,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { Suspense, useCallback, useDeferredValue, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { DeleteAppForm } from '@/app/components/app/delete-app-form'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { ResourceCardGrid, ResourceCardSkeleton } from '@/app/components/base/resource-card'
import { getAdjacentResourceCardEntries } from '@/app/components/base/resource-card/adjacent-entries'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { AppImportFileDropHint } from '@/features/app-creation/app-import-file-drop'
import { AppPlanLockDialog } from '@/features/subscription-downgrade/app-plan-lock-dialog'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { retryUnlessRefused } from '@/service/prefetch-query'
import { getErrorMessage } from '@/utils/error-message'
import { AppCard } from './app-card'
import { AppListDialogs } from './app-list-dialogs'
import { supportsPublishStatusFilter } from './app-type'
import { APP_LIST_GRID_CLASS_NAME } from './constants'
import Empty from './empty'
import FirstEmptyState from './first-empty-state'
import { useAppListTour } from './hooks/use-app-list-tour'
import { useWorkflowOnlineUsers } from './hooks/use-workflow-online-users'
import { appsListInfiniteOptions, appsStarredQueryOptions } from './queries'
import { ALL_APPS_HEADING_ID, AppListSectionHeading, StarredAppList } from './starred-app-list'

const STEP_BY_STEP_TOUR_APP_ROW_CARD_COUNT = 4
const emptyStarredApps: AppPartial[] = []

const getPreloadDistance = (scrollContainer: Element) =>
  Math.max(160, Math.min(scrollContainer.clientHeight * 0.25, 320))

type DeleteAppDialogPayload = Pick<AppPartial, 'id' | 'name'> & {
  fallbackFocus: RefObject<HTMLElement | null>
  adjacentFocusTargets: HTMLElement[]
}

type AppListCatalogProps = {
  appListQuery: AppListQuery
  canCreateApp: boolean
  canUpgrade: boolean
  creationRestricted: boolean
  hasActiveFilters: boolean
  isBuilderEnabled: boolean
  isBuilderFeaturePending?: boolean
  onCreateBlank: () => void
  onCreateLearnDify?: (app: RecommendedAppResponse) => void
  onCreateTemplate: () => void
  onImportDSL: () => void
  onOpenTagManagement: () => void
  onTryLearnDify?: (app: RecommendedAppResponse) => void
  scrollViewportRef: RefObject<HTMLDivElement | null>
}

type AppListCatalogContentProps = Omit<AppListCatalogProps, 'appListQuery'> & {
  appListPages: AppPagination[]
  hasNextPage: boolean
  isFetchNextPageError: boolean
  isError: boolean
  isFetching: boolean
  isFetchingNextPage: boolean
  isStale: boolean
  onFetchNextPage: () => Promise<unknown>
  starredApps: AppPartial[]
  systemFeatures: GetSystemFeaturesResponse
  isCollaborationEnabled: boolean
}

function CatalogSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div className="relative grow" role="status" aria-label={t(($) => $.loading, { ns: 'common' })}>
      <div className={APP_LIST_GRID_CLASS_NAME}>
        <ResourceCardSkeleton subtitle />
      </div>
    </div>
  )
}

function AppListCatalogContent({
  appListPages,
  canCreateApp,
  canUpgrade,
  creationRestricted,
  hasActiveFilters,
  hasNextPage,
  isFetchNextPageError,
  isError,
  isFetching,
  isFetchingNextPage,
  isStale,
  isCollaborationEnabled,
  isBuilderEnabled,
  isBuilderFeaturePending = false,
  onCreateBlank,
  onCreateLearnDify,
  onCreateTemplate,
  onFetchNextPage,
  onImportDSL,
  onOpenTagManagement,
  onTryLearnDify,
  starredApps,
  scrollViewportRef,
  systemFeatures,
}: AppListCatalogContentProps) {
  const { t } = useTranslation(['app', 'common'])
  const [planLockDialog] = useState(() => createDialogHandle())
  const [deleteDialog] = useState(() => createAlertDialogHandle<DeleteAppDialogPayload>())
  const [appListDialogs] = useState<AppListDialogHandles>(() => ({
    edit: createDialogHandle(),
    duplicate: createDialogHandle(),
    switchApp: createDialogHandle(),
    exportSecrets: createAlertDialogHandle(),
  }))
  const deletion = useMutation(
    consoleQuery.apps.byAppId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const openDeleteDialog = useCallback(
    (app: Pick<AppPartial, 'id' | 'name'>, item: HTMLLIElement | null) =>
      deleteDialog.openWithPayload({
        ...app,
        adjacentFocusTargets: getAdjacentResourceCardEntries(item),
        fallbackFocus: { current: null },
      }),
    [deleteDialog],
  )

  const apps = useMemo(() => appListPages.flatMap(({ data: pageApps }) => pageApps), [appListPages])
  const hasLockedApps =
    apps.some((app) => app.status === 'disabled') ||
    starredApps.some((app) => app.status === 'disabled')
  const workflowOnlineUserAppIds = useMemo(() => {
    const appIds = new Set<string>()
    apps.forEach((app) => {
      if (app.status !== 'disabled' && (app.mode === 'workflow' || app.mode === 'advanced-chat'))
        appIds.add(app.id)
    })
    return Array.from(appIds)
  }, [apps])

  const { onlineUsersMap: workflowOnlineUsersMap } = useWorkflowOnlineUsers({
    appIds: workflowOnlineUserAppIds,
    enabled: isCollaborationEnabled,
  })

  const hasResolvedFirstPage = appListPages.length > 0
  const hasAnyApp = (appListPages[0]?.total ?? 0) > 0
  const emptyMessage = t(($) => $['filterEmpty.noApps'], { ns: 'app' })
  const resultStatusMessage =
    !isError && !isStale && hasResolvedFirstPage && !hasAnyApp ? emptyMessage : ''
  const showFirstEmptyState =
    !isStale && !hasAnyApp && canCreateApp && hasResolvedFirstPage && !hasActiveFilters
  const showNoCreateEmptyState =
    !isStale && !hasAnyApp && !canCreateApp && hasResolvedFirstPage && !hasActiveFilters
  const { shouldHighlightAllAppsRow, shouldHighlightStarredAppRow, shouldOpenFirstAppActionMenu } =
    useAppListTour({
      canCreateApp,
      hasAnyApp,
      hasResolvedFirstPage,
      hasStarredApps: starredApps.length > 0,
      isBuilderEnabled,
      isBuilderFeaturePending,
      showFirstEmptyState,
      showNoCreateEmptyState,
    })

  return (
    <>
      <span className="sr-only" role="status">
        {resultStatusMessage}
      </span>
      {showFirstEmptyState ? (
        isBuilderFeaturePending ? (
          <CatalogSkeleton />
        ) : (
          <FirstEmptyState
            isBuilderEnabled={isBuilderEnabled}
            onCreateBlank={onCreateBlank}
            onCreateLearnDify={onCreateLearnDify}
            onCreateTemplate={onCreateTemplate}
            onImportDSL={onImportDSL}
            onTryLearnDify={onTryLearnDify}
            showLearnDify={systemFeatures.enable_learn_app}
          />
        )
      ) : (
        <>
          {starredApps.length > 0 && (
            <StarredAppList
              apps={starredApps}
              planLockDialog={planLockDialog}
              dialogs={appListDialogs}
              onDelete={openDeleteDialog}
              stepByStepTourCardTarget={
                shouldHighlightStarredAppRow
                  ? STEP_BY_STEP_TOUR_TARGETS.studioNoCreateFirstAppCard
                  : undefined
              }
              stepByStepTourCardHighlightPart={
                shouldHighlightStarredAppRow
                  ? STEP_BY_STEP_TOUR_TARGETS.studioNoCreateFirstAppRowCard
                  : undefined
              }
              stepByStepTourHighlightedCardCount={
                shouldHighlightStarredAppRow ? STEP_BY_STEP_TOUR_APP_ROW_CARD_COUNT : 0
              }
            />
          )}
          {starredApps.length > 0 && (
            <AppListSectionHeading
              id={ALL_APPS_HEADING_ID}
              label={t(($) => $['studio.allApps'], { ns: 'app' })}
            />
          )}
          <div
            aria-busy={isFetching}
            className={cn('relative grow', !hasAnyApp && 'overflow-hidden')}
          >
            {hasAnyApp && starredApps.length === 0 && (
              <h2 id={ALL_APPS_HEADING_ID} className="sr-only">
                {t(($) => $['studio.allApps'], { ns: 'app' })}
              </h2>
            )}
            {hasAnyApp ? (
              <ResourceCardGrid aria-labelledby={ALL_APPS_HEADING_ID} className="px-8 pt-2">
                {apps.map((app, index) => (
                  <AppCard
                    key={app.id}
                    app={app}
                    planLockDialog={planLockDialog}
                    dialogs={appListDialogs}
                    onDelete={(item) => openDeleteDialog(app, item)}
                    onlineUsers={workflowOnlineUsersMap[app.id]}
                    onOpenTagManagement={onOpenTagManagement}
                    stepByStepTourActionMenuOpen={
                      index === 0 ? shouldOpenFirstAppActionMenu : undefined
                    }
                    stepByStepTourCardTarget={
                      index === 0
                        ? shouldHighlightAllAppsRow
                          ? STEP_BY_STEP_TOUR_TARGETS.studioNoCreateFirstAppCard
                          : canCreateApp
                            ? STEP_BY_STEP_TOUR_TARGETS.studioWithAppsFirstAppCard
                            : undefined
                        : undefined
                    }
                    stepByStepTourCardHighlightPart={
                      index < STEP_BY_STEP_TOUR_APP_ROW_CARD_COUNT && shouldHighlightAllAppsRow
                        ? STEP_BY_STEP_TOUR_TARGETS.studioNoCreateFirstAppRowCard
                        : undefined
                    }
                    stepByStepTourActionMenuHighlightPart={
                      index === 0 && shouldOpenFirstAppActionMenu
                        ? STEP_BY_STEP_TOUR_TARGETS.studioWithAppsFirstAppCardActionsMenu
                        : undefined
                    }
                  />
                ))}
                {hasNextPage && (
                  <li aria-hidden className="contents">
                    <ResourceCardSkeleton count={3} subtitle />
                  </li>
                )}
              </ResourceCardGrid>
            ) : (
              <div className={`content-start ${APP_LIST_GRID_CLASS_NAME}`}>
                <Empty
                  message={emptyMessage}
                  stepByStepTourTarget={
                    showNoCreateEmptyState
                      ? STEP_BY_STEP_TOUR_TARGETS.studioNoCreateEmpty
                      : undefined
                  }
                />
              </div>
            )}
            {hasNextPage && (
              <>
                {isFetchNextPageError && (
                  <div
                    className="absolute inset-x-0 bottom-0 flex h-41.5 items-center justify-center gap-2 bg-background-body system-xs-regular text-text-tertiary"
                    role="alert"
                  >
                    <span>{t(($) => $['errorBoundary.title'], { ns: 'common' })}</span>
                    <Button
                      loading={isFetchingNextPage}
                      size="sm"
                      variant="secondary"
                      onClick={() => void onFetchNextPage()}
                    >
                      {t(($) => $['operation.retry'], { ns: 'common' })}
                    </Button>
                  </div>
                )}
                <InfiniteScrollSentinel
                  canLoadMore={!isFetching && !isFetchNextPageError}
                  className="absolute inset-x-0 bottom-0"
                  onLoadMore={() => {
                    void onFetchNextPage()
                  }}
                  preloadDistance={getPreloadDistance}
                  scrollContainerRef={scrollViewportRef}
                />
              </>
            )}
          </div>
        </>
      )}

      {canCreateApp && !creationRestricted && !showFirstEmptyState && (
        <AppImportFileDropHint>
          {t(($) => $['newApp.dropDSLToCreateApp'], { ns: 'app' })}
        </AppImportFileDropHint>
      )}
      <AppListDialogs handles={appListDialogs} />
      {hasLockedApps && <AppPlanLockDialog handle={planLockDialog} canUpgrade={canUpgrade} />}
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && deletion.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) deletion.reset()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent
            finalFocus={() => {
              const fallback = payload?.fallbackFocus.current
              if (!fallback) return true
              const target =
                payload.adjacentFocusTargets.find((element) => element.isConnected) ?? fallback
              target.focus({ preventScroll: true })
              return false
            }}
          >
            {payload && (
              <DeleteAppForm
                appName={payload.name}
                isPending={deletion.isPending}
                error={
                  deletion.isError
                    ? `${t(($) => $.appDeleteFailed, { ns: 'app' })}: ${getErrorMessage(deletion.error) ?? ''}`
                    : undefined
                }
                onSubmit={() => {
                  if (deletion.isPending) return
                  deletion.mutate(
                    { params: { app_id: payload.id } },
                    {
                      onSuccess: () => {
                        payload.fallbackFocus.current = scrollViewportRef.current
                        deleteDialog.close()
                      },
                    },
                  )
                }}
              />
            )}
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}

function AppListCatalogResults({
  appListQuery,
  isStale,
  ...props
}: AppListCatalogProps & { isStale: boolean }) {
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: isCollaborationEnabled = false } = useQuery(
    consoleQuery.features.get.queryOptions({
      retry: false,
      select: (features) => features.workflow_collaboration_enabled,
    }),
  )
  const refetchInterval = isCollaborationEnabled ? 10_000 : false
  const canRefetchFavorites =
    useIsMutating({ mutationKey: consoleQuery.apps.byAppId.star.key({ type: 'mutation' }) }) === 0
  const starredOptions = appsStarredQueryOptions(appListQuery)
  // The list suspends before `useQuery` could send this request. `useQuery` then joins it, and a
  // prefetch does not retry by default.
  usePrefetchQuery({ ...starredOptions, retry: retryUnlessRefused })
  const appList = useSuspenseInfiniteQuery({
    ...appsListInfiniteOptions(appListQuery),
    refetchInterval,
  })
  // Not useSuspenseQuery: the catalog stays usable when only the starred apps fail.
  const starredAppList = useQuery({
    ...starredOptions,
    refetchInterval:
      canRefetchFavorites && supportsPublishStatusFilter(appListQuery.mode ?? 'all')
        ? refetchInterval
        : false,
    refetchOnMount: canRefetchFavorites,
    refetchOnReconnect: canRefetchFavorites,
    refetchOnWindowFocus: canRefetchFavorites,
  })

  if (starredAppList.data === undefined && !starredAppList.error) return <CatalogSkeleton />

  return (
    <AppListCatalogContent
      {...props}
      appListPages={appList.data.pages}
      hasNextPage={appList.hasNextPage}
      isFetchNextPageError={appList.isFetchNextPageError}
      isError={appList.isError}
      isFetching={appList.isFetching || isStale}
      isFetchingNextPage={appList.isFetchingNextPage}
      isStale={isStale}
      isCollaborationEnabled={isCollaborationEnabled}
      onFetchNextPage={() => appList.fetchNextPage({ cancelRefetch: false })}
      starredApps={starredAppList.data?.data ?? emptyStarredApps}
      systemFeatures={systemFeatures}
    />
  )
}

export function AppListCatalog({ appListQuery, ...props }: AppListCatalogProps) {
  // Keeps the current apps on screen while a changed filter loads, instead of the skeleton.
  const deferredQuery = useDeferredValue(appListQuery)

  return (
    <Suspense fallback={<CatalogSkeleton />}>
      <AppListCatalogResults
        {...props}
        appListQuery={deferredQuery}
        isStale={deferredQuery !== appListQuery}
      />
    </Suspense>
  )
}
