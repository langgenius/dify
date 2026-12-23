'use client'

import type { AgentPublicationCountsResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { DifyRosterQueryParams } from './queries'
import type { CreateFromDSLDialogPayload } from '@/features/app-creation/dsl-dialog'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
  useSuspenseInfiniteQuery,
} from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useQueryState, useQueryStates } from 'nuqs'
import { Suspense, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AppListPlanNotice } from '@/app/components/apps/app-list-plan-notice'
import { useAppListPlanLimits } from '@/app/components/apps/use-app-list-plan-limits'
import ErrorBoundary from '@/app/components/base/error-boundary'
import { PlanLimitDialog } from '@/app/components/billing/plan-limit/dialog'
import {
  AppImportFileDrop,
  AppImportFileDropHint,
} from '@/features/app-creation/app-import-file-drop'
import CreateFromDSLDialog from '@/features/app-creation/dsl-dialog'
import { AppRetention } from '@/features/subscription-downgrade/app-retention'
import { TagManagementDialogContent } from '@/features/tag-management/tag-management-dialog'
import { consoleQuery } from '@/service/console'
import { useCanImportAgents } from '../permissions'
import { AgentRosterList } from './components/agent-roster-list'
import { RosterToolbar } from './components/roster-toolbar'
import { buildDifyRosterQueryInput, difyRosterInfiniteOptions } from './queries'
import {
  rosterCreatedByMeQueryParser,
  rosterFilterQueryParser,
  rosterKeywordQueryParser,
  rosterQueryParamNames,
  rosterSortByQueryParser,
  rosterTagIdsQueryParser,
} from './query-params'

const rosterFilters = {
  [rosterQueryParamNames.keyword]: rosterKeywordQueryParser,
  [rosterQueryParamNames.filter]: rosterFilterQueryParser,
  [rosterQueryParamNames.createdByMe]: rosterCreatedByMeQueryParser,
  [rosterQueryParamNames.tagIds]: rosterTagIdsQueryParser,
}
const EMPTY_PUBLICATION_COUNTS: AgentPublicationCountsResponse = {
  drafts: 0,
  published: 0,
}

function RosterResults({
  labelledBy,
  params,
  isStale,
  canImport,
  canUpgrade,
  creationRestricted,
  onClearFilters,
  onOpenTagManagement,
}: {
  labelledBy: string
  params: DifyRosterQueryParams
  isStale: boolean
  canImport: boolean
  canUpgrade: boolean
  creationRestricted: boolean
  onClearFilters: () => void
  onOpenTagManagement: () => void
}) {
  const { t } = useTranslation(['agentRoster'])
  const {
    data,
    isFetching,
    isFetchingNextPage,
    isFetchNextPageError,
    fetchNextPage,
    hasNextPage,
    isRefetchError,
    refetch,
  } = useSuspenseInfiniteQuery(difyRosterInfiniteOptions(params))
  const agents = data.pages.flatMap((page) => page.data)
  const { keyword, filter, createdByMe, tagIds } = params

  return (
    <>
      <AgentRosterList
        aria-labelledby={labelledBy}
        state={{
          status: 'ready',
          agents,
          emptyState:
            keyword || filter !== 'all' || createdByMe || tagIds.length
              ? { type: 'filtered', onClearFilters }
              : 'roster',
          footer: isFetchNextPageError
            ? { status: 'error', onRetry: () => void fetchNextPage() }
            : isRefetchError
              ? { status: 'error', onRetry: () => void refetch() }
              : hasNextPage
                ? {
                    status: 'load-more',
                    isLoading: isFetchingNextPage,
                    onLoadMore: () => void fetchNextPage(),
                  }
                : { status: 'none' },
          isFetching: isFetching || isStale,
        }}
        onOpenTagManagement={onOpenTagManagement}
        canUpgrade={canUpgrade}
        creationRestricted={creationRestricted}
      />
      {canImport && !creationRestricted && agents.length > 0 && (
        <AppImportFileDropHint>{t(($) => $['roster.dropDSLToCreateAgent'])}</AppImportFileDropHint>
      )}
    </>
  )
}

export function DifyRoster({ labelledBy }: { labelledBy: string }) {
  const { t } = useTranslation(['app', 'billing'])
  const queryClient = useQueryClient()
  const canImport = useCanImportAgents()
  const plan = useAppListPlanLimits()
  const [showCreationLimitDialog, setShowCreationLimitDialog] = useState(false)
  // DSL import has no URL; it holds the file dropped on the roster, if any.
  const [dslDialog] = useState(() => createDialogHandle<CreateFromDSLDialogPayload>())
  const [filters, setFilters] = useQueryStates(rosterFilters)
  const { keyword, filter: rosterFilter, created_by_me: createdByMe, tag_ids: urlTagIds } = filters
  const allStatusRef = useRef<HTMLButtonElement>(null)
  const tagCatalog = useQuery(
    consoleQuery.tags.get.queryOptions({
      input: { query: { type: 'agent' } },
      enabled: urlTagIds.length > 0,
      refetchOnMount: 'always',
    }),
  )
  const tagIds = useMemo(() => {
    if (!urlTagIds.length || !tagCatalog.isSuccess || tagCatalog.isFetching) return urlTagIds
    const availableIds = new Set(tagCatalog.data.map((tag) => tag.id))
    return urlTagIds.filter((id) => availableIds.has(id))
  }, [urlTagIds, tagCatalog.data, tagCatalog.isSuccess, tagCatalog.isFetching])
  useEffect(() => {
    if (tagIds.length === urlTagIds.length) return
    void setFilters({ tag_ids: tagIds })
  }, [tagIds, urlTagIds, setFilters])
  const scrollViewportRef = useRef<HTMLDivElement>(null)
  const [tagManagementDialog] = useState(() => createDialogHandle())
  const [sortBy] = useQueryState(rosterQueryParamNames.sortBy, rosterSortByQueryParser)
  const trimmedKeyword = keyword.trim()
  const delayedKeyword = useDebouncedValue(trimmedKeyword, 300)
  const debouncedKeyword = trimmedKeyword ? delayedKeyword : ''
  const resetRosterPagination = (input: ReturnType<typeof buildDifyRosterQueryInput>) => {
    queryClient.removeQueries({
      queryKey: consoleQuery.agent.get.key({ type: 'infinite', input }),
      exact: true,
      type: 'inactive',
    })
    scrollViewportRef.current?.scrollTo({ top: 0 })
  }

  const params = useMemo(
    () => ({ keyword: debouncedKeyword, tagIds, createdByMe, filter: rosterFilter, sortBy }),
    [debouncedKeyword, tagIds, createdByMe, rosterFilter, sortBy],
  )
  // Keeps the current agents on screen while a changed filter loads, instead of the skeleton.
  const deferredParams = useDeferredValue(params)
  // Not useSuspenseInfiniteQuery: the toolbar stays usable while its counts load.
  const { data: publicationCounts = EMPTY_PUBLICATION_COUNTS, dataUpdatedAt } = useInfiniteQuery({
    ...difyRosterInfiniteOptions(params),
    placeholderData: keepPreviousData,
    select: ({ pages }) => pages[0]?.publication_counts,
  })
  const clearFilters = () => {
    resetRosterPagination(
      buildDifyRosterQueryInput(1, {
        keyword: '',
        tagIds: [],
        createdByMe: false,
        filter: 'all',
        sortBy,
      }),
    )
    void setFilters(null)
    allStatusRef.current?.focus()
  }
  const openTagManagement = () => tagManagementDialog.open(null)

  return (
    <>
      <AppImportFileDrop
        disabled={!canImport || plan.showCreationLimit}
        onFileSelect={(file) => dslDialog.openWithPayload({ droppedFile: file })}
        className="flex min-h-0 flex-1 flex-col"
      >
        <div
          ref={scrollViewportRef}
          className="flex min-h-0 flex-1 flex-col overflow-x-hidden overflow-y-auto overscroll-contain"
        >
          <div className="sticky top-0 z-10 shrink-0 bg-background-body px-2 pt-3.5 pb-2 sm:px-8">
            <RosterToolbar
              allStatusRef={allStatusRef}
              publicationCounts={publicationCounts}
              tagIds={tagIds}
              onTagIdsChange={(nextIds) => {
                resetRosterPagination(
                  buildDifyRosterQueryInput(1, {
                    keyword: debouncedKeyword,
                    tagIds: nextIds,
                    createdByMe,
                    filter: rosterFilter,
                    sortBy,
                  }),
                )
                void setFilters({ tag_ids: nextIds })
              }}
              onOpenTagManagement={openTagManagement}
              onImportDSL={canImport ? () => dslDialog.openWithPayload({}) : undefined}
              onOpenCreationLimit={
                plan.showCreationLimit ? () => setShowCreationLimitDialog(true) : undefined
              }
            />
          </div>
          <AppRetention
            fallback={
              plan.exceededLimit !== null && (
                <AppListPlanNotice limit={plan.exceededLimit} canUpgrade={plan.canUpgrade} />
              )
            }
          />

          <ErrorBoundary
            // The counts share the list's query, so their refetch can recover a failed list.
            resetKeys={[JSON.stringify(deferredParams), dataUpdatedAt]}
            fallback={(_, retry) => (
              <AgentRosterList
                aria-labelledby={labelledBy}
                state={{ status: 'error', onRetry: retry }}
                onOpenTagManagement={openTagManagement}
              />
            )}
          >
            <Suspense
              fallback={
                <AgentRosterList
                  aria-labelledby={labelledBy}
                  state={{ status: 'pending' }}
                  onOpenTagManagement={openTagManagement}
                />
              }
            >
              <RosterResults
                labelledBy={labelledBy}
                params={deferredParams}
                isStale={deferredParams !== params}
                canImport={canImport}
                canUpgrade={plan.canUpgrade}
                creationRestricted={plan.showCreationLimit}
                onClearFilters={clearFilters}
                onOpenTagManagement={openTagManagement}
              />
            </Suspense>
          </ErrorBoundary>
        </div>
        <Dialog handle={tagManagementDialog}>
          <TagManagementDialogContent type="agent" />
        </Dialog>
      </AppImportFileDrop>
      {canImport && !plan.showCreationLimit && (
        <CreateFromDSLDialog handle={dslDialog} listMode="agent" />
      )}
      {plan.showCreationLimit && (
        <PlanLimitDialog
          title={t(($) => $['studio.activeAppLimit.dialogTitle'], { ns: 'app' })}
          description={
            plan.canUpgrade
              ? t(($) => $['studio.activeAppLimit.dialogDescription'], { ns: 'app' })
              : t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })
          }
          upgradeLabelKey={plan.canUpgrade ? undefined : null}
          open={showCreationLimitDialog}
          onClose={() => setShowCreationLimitDialog(false)}
        />
      )}
    </>
  )
}
