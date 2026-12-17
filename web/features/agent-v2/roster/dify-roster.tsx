'use client'

import type { AgentPublicationCountsResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentRosterListState } from './components/agent-roster-list'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useQueryState, useQueryStates } from 'nuqs'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AppListPlanNotice } from '@/app/components/apps/app-list-plan-notice'
import { useAppListPlanLimits } from '@/app/components/apps/use-app-list-plan-limits'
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

export function DifyRoster({ labelledBy }: { labelledBy: string }) {
  const { t } = useTranslation(['agentRoster', 'app', 'billing'])
  const queryClient = useQueryClient()
  const canImport = useCanImportAgents()
  const plan = useAppListPlanLimits()
  const [showCreationLimitDialog, setShowCreationLimitDialog] = useState(false)
  // DSL import has no URL; it holds the file dropped on the roster, if any.
  const [dslImport, setDSLImport] = useState<{ droppedFile?: File } | null>(null)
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

  const {
    data: rosterPages,
    isPending,
    isFetching,
    isFetchingNextPage,
    isFetchNextPageError,
    fetchNextPage,
    hasNextPage,
    isLoadingError,
    isRefetchError,
    refetch,
  } = useInfiniteQuery(
    difyRosterInfiniteOptions({
      keyword: debouncedKeyword,
      tagIds,
      createdByMe,
      filter: rosterFilter,
      sortBy,
    }),
  )

  const rosterItems = rosterPages?.pages.flatMap((page) => page.data) ?? []
  const publicationCounts = rosterPages?.pages[0]?.publication_counts ?? EMPTY_PUBLICATION_COUNTS
  const listState: AgentRosterListState = isLoadingError
    ? { status: 'error', onRetry: () => void refetch() }
    : isPending
      ? { status: 'pending' }
      : {
          status: 'ready',
          agents: rosterItems,
          emptyState:
            debouncedKeyword || rosterFilter !== 'all' || createdByMe || tagIds.length
              ? {
                  type: 'filtered',
                  onClearFilters: () => {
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
                  },
                }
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
          isFetching,
        }
  const openTagManagement = () => tagManagementDialog.open(null)

  return (
    <>
      <AppImportFileDrop
        disabled={!canImport || plan.showCreationLimit}
        onFileSelect={(file) => setDSLImport({ droppedFile: file })}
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
              onImportDSL={canImport ? () => setDSLImport({}) : undefined}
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

          <AgentRosterList
            aria-labelledby={labelledBy}
            state={listState}
            onOpenTagManagement={openTagManagement}
            canUpgrade={plan.canUpgrade}
            creationRestricted={plan.showCreationLimit}
          />
          {canImport && !plan.showCreationLimit && rosterItems.length > 0 && (
            <AppImportFileDropHint>
              {t(($) => $['roster.dropDSLToCreateAgent'])}
            </AppImportFileDropHint>
          )}
        </div>
        <Dialog handle={tagManagementDialog}>
          <TagManagementDialogContent type="agent" />
        </Dialog>
      </AppImportFileDrop>
      {canImport && !plan.showCreationLimit && (
        <CreateFromDSLDialog
          open={dslImport !== null}
          listMode="agent"
          droppedFile={dslImport?.droppedFile}
          onOpenChange={(open) => {
            if (!open) setDSLImport(null)
          }}
        />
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
