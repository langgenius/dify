'use client'

import type { KnowledgeUpgrade } from '../upgrade/knowledge-upgrade-context-value'
import {
  AlertDialog,
  AlertDialogContent,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
} from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import { createParser, parseAsString, useQueryState } from 'nuqs'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { KnowledgeStorageLimitDialog } from '@/app/components/billing/plan-limit/knowledge-storage'
import { useKnowledgeStorageLimit } from '@/app/components/billing/plan-limit/use-knowledge-storage-limit'
import { CreatorFilter } from '@/app/components/datasets/creator-filter'
import { creatorIdsParser } from '@/app/components/datasets/creator-filter-query'
import { MAIN_NAV_APP_CARD_GRID_CLASS_NAME } from '@/app/components/main-nav/app-card-grid'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { knowledgeFsUploadEnabledAtom } from '@/features/knowledge-fs-availability/state'
import { TagFilter } from '@/features/tag-management/tag-filter'
import { TagManagementDialog } from '@/features/tag-management/tag-management-dialog'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { hasPermission } from '@/utils/permission'
import { DeleteKnowledgeForm } from '../delete-knowledge-form'
import { KnowledgeUpgradeCard } from '../upgrade/knowledge-upgrade-card'
import { useKnowledgeUpgrade } from '../upgrade/knowledge-upgrade-context-value'
import { matchesKnowledgeUpgradeFilters } from '../upgrade/knowledge-upgrade-filters'
import { KnowledgeSpaceCard } from './knowledge-space-card'
import { NewKnowledgeEmptyState, NewKnowledgeLoadingState, NewKnowledgePageState } from './states'

const PAGE_SIZE = 30
const UPGRADE_DATASET_BATCH_SIZE = 50
const UPGRADE_FAILED_JOB_LIMIT = 100
const UPGRADE_HIGHLIGHT_DURATION = 5_000
const TAG_FILTER_MAX_ID_LENGTH = 255
const TAG_FILTER_MAX_SELECTION = 100
const searchParser = parseAsString.withDefault('').withOptions({
  history: 'replace',
})

function normalizeTagIds(tagIds: string[]) {
  return [...new Set(tagIds)]
    .filter((tagId) => tagId.length > 0 && tagId.length <= TAG_FILTER_MAX_ID_LENGTH)
    .slice(0, TAG_FILTER_MAX_SELECTION)
}

function batchUpgradeDatasetIds(datasetIds: string[]) {
  return Array.from(
    { length: Math.ceil(datasetIds.length / UPGRADE_DATASET_BATCH_SIZE) },
    (_, index) =>
      datasetIds.slice(
        index * UPGRADE_DATASET_BATCH_SIZE,
        (index + 1) * UPGRADE_DATASET_BATCH_SIZE,
      ),
  )
}

function selectUpgradeRecoveryJobs(jobs: KnowledgeUpgrade['job'][]) {
  let failedJobCount = 0
  return jobs.filter((job) => {
    if (job.status !== 'failed') return true

    failedJobCount += 1
    return failedJobCount <= UPGRADE_FAILED_JOB_LIMIT
  })
}

const tagIdsParser = createParser<string[]>({
  eq: (left, right) =>
    left.length === right.length && left.every((tagId, index) => tagId === right[index]),
  parse: (query) => normalizeTagIds(query.split(';')),
  serialize: (tagIds) => normalizeTagIds(tagIds).join(';'),
})
  .withDefault([])
  .withOptions({ history: 'push' })

function isUnavailableError(error: unknown) {
  const status = getHttpErrorStatus(error)
  return status === 404 || status === 503
}

export function NewKnowledgeList() {
  const { t } = useTranslation(['knowledgeSpace', 'dataset'])
  const { t: tCommon } = useTranslation(['common'])
  const listRef = useRef<HTMLElement>(null)
  const [deleteDialog] = useState(() =>
    createAlertDialogHandle<{
      id: string
      name: string
      adjacentFocusTargets: HTMLElement[]
      fallbackFocus: { current: HTMLElement | null }
    }>(),
  )
  const deletion = useMutation(
    consoleQuery.knowledgeFs.spaces.byControlSpaceId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const [showTagManagementDialog, setShowTagManagementDialog] = useState(false)
  const [highlightedControlSpaceId, setHighlightedControlSpaceId] = useState<string>()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const uploadAvailable = useAtomValue(knowledgeFsUploadEnabledAtom)
  const { dismissUpgrade, settleUpgrade, upgrades } = useKnowledgeUpgrade()
  const canCreate = hasPermission(workspacePermissionKeys, 'dataset.create_and_management')
  const { canUpgrade, storageLimit } = useKnowledgeStorageLimit(canCreate)
  const [showStorageLimit, setShowStorageLimit] = useState(false)
  const canConnect = hasPermission(workspacePermissionKeys, 'dataset.external.connect')
  const createLabel = tCommon(($) => $['operation.create'])
  const [searchValue, setSearchValue] = useQueryState('query', searchParser)
  const debouncedSearchValue = useDebouncedValue(searchValue.trim(), 300)
  const [creatorIds, setCreatorIds] = useQueryState('creator_ids', creatorIdsParser)
  const [tagIds, setTagIds] = useQueryState('tag_ids', tagIdsParser)
  const knowledgeSpacesQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      input: (pageParam) => ({
        query: {
          limit: PAGE_SIZE,
          page: pageParam,
          ...(creatorIds.length > 0 ? { creator_ids: creatorIds } : {}),
          ...(tagIds.length > 0 ? { tag_ids: tagIds } : {}),
          ...(debouncedSearchValue ? { query: debouncedSearchValue } : {}),
        },
      }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
      placeholderData: keepPreviousData,
    }),
  )
  const upgradeJobsQuery = useQuery(consoleQuery.datasets.knowledgeFsUpgradeJobs.get.queryOptions())
  const upgradeRecoveryJobs = selectUpgradeRecoveryJobs(upgradeJobsQuery.data?.data ?? [])
  const upgradeDatasetIds = [...new Set(upgradeRecoveryJobs.map((job) => job.old_dataset_id))]
  const upgradeDatasetIdBatches = batchUpgradeDatasetIds(upgradeDatasetIds)
  const upgradeDatasetsQueries = useQueries({
    queries: upgradeDatasetIdBatches.map((datasetIds) =>
      consoleQuery.datasets.get.queryOptions({ input: { query: { ids: datasetIds } } }),
    ),
  })
  const knowledgeSpaces = knowledgeSpacesQuery.data?.pages.flatMap((page) => page.data) ?? []
  const upgradeDatasetsById = new Map(
    upgradeDatasetsQueries.flatMap(
      (query) => query.data?.data.map((dataset) => [dataset.id, dataset] as const) ?? [],
    ),
  )
  const upgradeRecoveryPending =
    upgradeJobsQuery.isPending || upgradeDatasetsQueries.some((query) => query.isPending)
  const upgradeRecoveryError =
    upgradeJobsQuery.error ?? upgradeDatasetsQueries.find((query) => query.error)?.error
  const activeUpgradeDatasetIds = new Set(
    upgradeRecoveryJobs.flatMap((job) =>
      job.status === 'queued' || job.status === 'running' ? [job.old_dataset_id] : [],
    ),
  )
  const recoveredUpgrades = upgradeRecoveryJobs.flatMap((job) => {
    const dataset = upgradeDatasetsById.get(job.old_dataset_id)
    const discovery = dataset?.knowledge_fs_upgrade
    return dataset
      ? [
          {
            canRetry:
              job.status === 'failed' &&
              !activeUpgradeDatasetIds.has(job.old_dataset_id) &&
              Boolean(discovery?.can_retry || discovery?.can_upgrade),
            dataset,
            job,
          },
        ]
      : []
  })
  const upgradesByJobId = new Map<string, KnowledgeUpgrade>(
    recoveredUpgrades.map((upgrade) => [upgrade.job.id, upgrade]),
  )
  upgrades.forEach((upgrade) => {
    const recoveredUpgrade = upgradesByJobId.get(upgrade.job.id)
    if (!recoveredUpgrade) {
      upgradesByJobId.set(upgrade.job.id, upgrade)
      return
    }
    if (upgrade.job.status === 'succeeded') {
      upgradesByJobId.set(upgrade.job.id, {
        ...recoveredUpgrade,
        job: upgrade.job,
      })
    }
  })
  const visibleUpgrades = [...upgradesByJobId.values()]
  const pendingUpgradeCards = visibleUpgrades.filter(
    (upgrade) =>
      matchesKnowledgeUpgradeFilters(upgrade, {
        creatorIds,
        query: debouncedSearchValue,
        tagIds,
      }) &&
      (upgrade.job.status !== 'succeeded' ||
        !upgrade.job.new_control_space_id ||
        !knowledgeSpaces.some(
          (knowledgeSpace) => knowledgeSpace.control_space_id === upgrade.job.new_control_space_id,
        )),
  )
  const pendingUpgradeControlSpaceIds = new Set(
    pendingUpgradeCards.flatMap((upgrade) =>
      upgrade.job.new_control_space_id ? [upgrade.job.new_control_space_id] : [],
    ),
  )
  const visibleKnowledgeSpaces = knowledgeSpaces.filter(
    (knowledgeSpace) => !pendingUpgradeControlSpaceIds.has(knowledgeSpace.control_space_id),
  )
  const hasVisibleKnowledge = visibleKnowledgeSpaces.length > 0 || pendingUpgradeCards.length > 0

  const refetchUpgradeRecovery = () => {
    void upgradeJobsQuery.refetch()
    upgradeDatasetsQueries.forEach((query) => void query.refetch())
  }

  useEffect(() => {
    const visibleControlSpaceIds = new Set(
      knowledgeSpacesQuery.data?.pages.flatMap((page) =>
        page.data.map((knowledgeSpace) => knowledgeSpace.control_space_id),
      ) ?? [],
    )
    upgrades.forEach((upgrade) => {
      if (
        upgrade.job.status === 'succeeded' &&
        upgrade.job.new_control_space_id &&
        visibleControlSpaceIds.has(upgrade.job.new_control_space_id) &&
        !upgradeJobsQuery.data?.data.some((job) => job.id === upgrade.job.id)
      ) {
        dismissUpgrade(upgrade.job.id)
      }
    })
  }, [dismissUpgrade, knowledgeSpacesQuery.data, upgradeJobsQuery.data, upgrades])

  useEffect(() => {
    if (!highlightedControlSpaceId) return

    const timeoutId = window.setTimeout(
      () => setHighlightedControlSpaceId(undefined),
      UPGRADE_HIGHLIGHT_DURATION,
    )
    return () => window.clearTimeout(timeoutId)
  }, [highlightedControlSpaceId])

  return (
    <section
      ref={listRef}
      tabIndex={-1}
      aria-label={t(($) => $.new)}
      className="relative flex grow flex-col overflow-y-auto bg-background-body focus-visible:outline-2 focus-visible:outline-state-accent-solid"
    >
      <header className="sticky top-0 z-10 flex flex-wrap items-center justify-between gap-2 bg-background-body px-4 pt-3.5 pb-2 sm:px-8">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
          <TagFilter
            type="knowledge"
            value={tagIds}
            onChange={(nextTagIds) => void setTagIds(nextTagIds)}
            onOpenTagManagement={() => setShowTagManagementDialog(true)}
            showLeadingIcon={false}
            triggerClassName="min-w-0"
          />
          <CreatorFilter
            value={creatorIds}
            onChange={(nextCreatorIds) => void setCreatorIds(nextCreatorIds)}
          />
          <SearchInput
            className="w-full min-w-0 sm:w-50"
            value={searchValue}
            onValueChange={(value) => void setSearchValue(value || null)}
          />
        </div>
        <div className="flex items-center gap-2">
          {canCreate &&
            (storageLimit === null ? (
              <Link
                href="/datasets/new/create"
                className={cn(
                  buttonVariants({ variant: 'primary', size: 'md' }),
                  'w-24 gap-0.5 overflow-hidden p-2!',
                )}
              >
                <span aria-hidden className="i-ri-add-line size-4 shrink-0" />
                <span className="ps-1">{createLabel}</span>
              </Link>
            ) : (
              <Button
                variant="primary"
                className="px-2 shadow-xs"
                aria-haspopup="dialog"
                onClick={() => setShowStorageLimit(true)}
              >
                <span aria-hidden className="i-ri-lock-line size-4 shrink-0" />
                <span>{createLabel}</span>
                <span aria-hidden className="i-ri-arrow-down-s-line size-4 shrink-0" />
              </Button>
            ))}
        </div>
      </header>
      {storageLimit !== null && (
        <KnowledgeStorageLimitDialog
          limit={storageLimit}
          canUpgrade={canUpgrade}
          open={showStorageLimit}
          onClose={() => setShowStorageLimit(false)}
        />
      )}
      <div className="flex min-h-0 flex-1 flex-col">
        {knowledgeSpacesQuery.isPending ||
        (knowledgeSpacesQuery.isPlaceholderData && !hasVisibleKnowledge) ||
        (upgradeRecoveryPending && !hasVisibleKnowledge) ? (
          <div className="px-4 pt-2 pb-8 sm:px-8">
            <NewKnowledgeLoadingState />
          </div>
        ) : knowledgeSpacesQuery.error && !knowledgeSpacesQuery.data ? (
          <div className="px-4 pt-2 pb-8 sm:px-8">
            {isUnavailableError(knowledgeSpacesQuery.error) ? (
              <NewKnowledgePageState
                title={t(($) => $.unavailableTitle)}
                description={t(($) => $.unavailableDescription)}
              />
            ) : (
              <NewKnowledgePageState
                title={t(($) => $.errorTitle)}
                description={t(($) => $.errorDescription)}
                action={
                  <Button onClick={() => void knowledgeSpacesQuery.refetch()}>
                    {tCommon(($) => $['operation.retry'])}
                  </Button>
                }
              />
            )}
          </div>
        ) : upgradeRecoveryError && !hasVisibleKnowledge ? (
          <div className="px-4 pt-2 pb-8 sm:px-8">
            <NewKnowledgePageState
              title={t(($) => $.errorTitle)}
              description={t(($) => $.errorDescription)}
              action={
                <Button onClick={refetchUpgradeRecovery}>
                  {tCommon(($) => $['operation.retry'])}
                </Button>
              }
            />
          </div>
        ) : debouncedSearchValue && !hasVisibleKnowledge ? (
          <div className="px-4 pt-2 pb-8 sm:px-8">
            <NewKnowledgePageState
              title={tCommon(($) => $['operation.noSearchResults'], {
                content: t(($) => $.knowledge, { ns: 'dataset' }),
              })}
              description={searchValue.trim()}
              action={
                <Button onClick={() => void setSearchValue(null)}>
                  {tCommon(($) => $['operation.clear'])}
                </Button>
              }
            />
          </div>
        ) : !hasVisibleKnowledge && creatorIds.length === 0 && tagIds.length === 0 ? (
          <NewKnowledgeEmptyState
            canConnect={canConnect}
            canCreate={canCreate}
            onStorageLimit={storageLimit !== null ? () => setShowStorageLimit(true) : undefined}
            uploadAvailable={uploadAvailable}
          />
        ) : !hasVisibleKnowledge ? (
          <div className="flex min-h-105 items-center justify-center px-6 text-center text-text-tertiary">
            {tCommon(($) => $['operation.noSearchResults'], {
              content: t(($) => $.knowledge, { ns: 'dataset' }),
            })}
          </div>
        ) : (
          <div className="px-4 pt-2 pb-8 sm:px-8">
            {upgradeRecoveryError && (
              <div className="mb-4 flex items-center justify-center gap-3" role="alert">
                <span>{t(($) => $.errorDescription)}</span>
                <Button onClick={refetchUpgradeRecovery}>
                  {tCommon(($) => $['operation.retry'])}
                </Button>
              </div>
            )}
            <ul
              // Safari list semantics: https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/list-style#accessibility
              role="list"
              aria-busy={knowledgeSpacesQuery.isPlaceholderData || undefined}
              className={cn(
                'gap-2.5',
                MAIN_NAV_APP_CARD_GRID_CLASS_NAME,
                knowledgeSpacesQuery.isPlaceholderData && 'opacity-60 transition-opacity',
              )}
              aria-label={t(($) => $.knowledge, { ns: 'dataset' })}
            >
              {pendingUpgradeCards.map((upgrade) => (
                <KnowledgeUpgradeCard
                  key={upgrade.job.id}
                  upgrade={upgrade}
                  highlighted={highlightedControlSpaceId === upgrade.job.new_control_space_id}
                  onSucceeded={setHighlightedControlSpaceId}
                  onSettled={settleUpgrade}
                />
              ))}
              {visibleKnowledgeSpaces.map((knowledgeSpace) => (
                <KnowledgeSpaceCard
                  key={knowledgeSpace.control_space_id}
                  knowledgeSpace={knowledgeSpace}
                  onDelete={(item) =>
                    deleteDialog.openWithPayload({
                      id: knowledgeSpace.control_space_id,
                      name:
                        knowledgeSpace.technical_summary?.name ?? knowledgeSpace.control_space_id,
                      adjacentFocusTargets: getAdjacentFocusTargets(item, (sibling) =>
                        sibling.querySelector<HTMLElement>(':scope > a[href], :scope > button'),
                      ),
                      fallbackFocus: { current: null },
                    })
                  }
                  highlighted={highlightedControlSpaceId === knowledgeSpace.control_space_id}
                  onOpenTagManagement={() => setShowTagManagementDialog(true)}
                />
              ))}
            </ul>
            {knowledgeSpacesQuery.isFetchNextPageError ? (
              <div className="mt-6 flex items-center justify-center gap-3" role="alert">
                <span>{t(($) => $.errorDescription)}</span>
                <Button onClick={() => void knowledgeSpacesQuery.fetchNextPage()}>
                  {tCommon(($) => $['operation.retry'])}
                </Button>
              </div>
            ) : knowledgeSpacesQuery.hasNextPage ? (
              <div className="mt-6 flex justify-center">
                <Button
                  loading={knowledgeSpacesQuery.isFetchingNextPage}
                  onClick={() => void knowledgeSpacesQuery.fetchNextPage()}
                >
                  {t(($) => $.loadMore)}
                </Button>
              </div>
            ) : null}
          </div>
        )}
      </div>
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
              <DeleteKnowledgeForm
                knowledgeName={payload.name}
                isPending={deletion.isPending}
                error={
                  deletion.error
                    ? getHttpErrorStatus(deletion.error) !== undefined
                      ? deletion.error.message
                      : tCommon(($) => $['api.actionFailed'])
                    : undefined
                }
                onSubmit={() => {
                  if (deletion.isPending) return
                  deletion.mutate(
                    { params: { control_space_id: payload.id } },
                    {
                      onSuccess: () => {
                        payload.fallbackFocus.current = listRef.current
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
      <TagManagementDialog
        type="knowledge"
        show={showTagManagementDialog}
        onClose={() => setShowTagManagementDialog(false)}
      />
    </section>
  )
}
