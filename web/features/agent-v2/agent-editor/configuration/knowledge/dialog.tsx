'use client'

import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { RefObject } from 'react'
import type { AgentKnowledgeRetrievalItem } from '@/features/agent-v2/agent-composer/form-state'
import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import {
  createDialogHandle,
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import { startTransition, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { SearchInput } from '@/app/components/base/search-input'
import {
  useKnowledgeValidationMessage,
  validateKnowledgeRetrievals,
} from '@/features/agent-v2/agent-composer/knowledge-validation'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { createClassicBinding, useClassicKnowledgeCatalog } from './classic-catalog'
import { AgentKnowledgeSettingsDialogContent } from './item-settings'
import { canBindSpace, isSpaceUnavailable } from './space-availability'

type ContentProps = {
  knowledgeFsEnabled: boolean
  initialBindings: AgentKnowledgeRetrievalItem[]
  onConfirm: (bindings: AgentKnowledgeRetrievalItem[]) => void
}

type SourceFilter = 'all' | 'spaces' | 'classic'

type SelectedSpaceEntry = {
  id: string
  controlSpaceId: string
  /** User overrides edited in Settings; undefined derives live from the spaces query. */
  customName?: string
  customDescription?: string
  /** Captured at selection time so off-page remote search still preserves the item on submit. */
  snapshotName: string
  snapshotDescription: string
}

type SettingsDialogPayload = {
  item: AgentKnowledgeRetrievalItem
  initialShowErrors?: boolean
}

const MAX_SPACE_BINDINGS = 10

type PickerOption = {
  key: string
  sourceKind: 'space' | 'binding' | 'dataset'
  sourceId: string
  dataset?: DatasetDetailWithPartialMembersResponse
  pendingItem?: AgentKnowledgeRetrievalItem
  name: string
  description?: string | null
  checked: boolean
  alreadyAdded: boolean
  disabled: boolean
  hasError: boolean
}

function KnowledgePickerRow({
  option,
  onToggle,
  onOpenSettings,
}: {
  option: PickerOption
  onToggle: (checked: boolean) => void
  onOpenSettings?: () => void
}) {
  const { t: tc } = useTranslation(['common'])
  const rowId = useId()
  const nameId = `${rowId}-name`
  const descId = `${rowId}-desc`
  const settingsId = `${rowId}-settings`

  return (
    <div
      className={cn(
        '-mx-2 flex min-h-13 items-center gap-3 rounded-lg px-2 py-1.5',
        !option.disabled && 'hover:bg-state-base-hover',
      )}
    >
      <label
        className={cn(
          'flex min-w-0 flex-1 items-start gap-2.5 py-0.5 select-none',
          option.disabled && 'cursor-not-allowed opacity-60',
        )}
      >
        <Checkbox
          className="mt-0.5"
          aria-labelledby={nameId}
          aria-describedby={option.description ? descId : undefined}
          checked={option.checked}
          disabled={option.disabled}
          onCheckedChange={(nextChecked) => onToggle(nextChecked)}
        />
        <span className="min-w-0 flex-1">
          <span
            id={nameId}
            className="block truncate system-sm-medium text-text-primary"
            title={option.name}
          >
            {option.name}
          </span>
          {!!option.description && (
            <span
              id={descId}
              className="block truncate system-xs-regular text-text-tertiary"
              title={option.description}
            >
              {option.description}
            </span>
          )}
        </span>
      </label>

      {option.alreadyAdded ? (
        <span className="shrink-0 system-xs-medium text-text-quaternary">
          {tc(($) => $['operation.added'])}
        </span>
      ) : (
        option.checked &&
        onOpenSettings && (
          <Button
            type="button"
            variant="secondary"
            size="small"
            className="shrink-0"
            aria-labelledby={`${settingsId} ${nameId}`}
            onClick={onOpenSettings}
          >
            <span id={settingsId}>{tc(($) => $['operation.settings'])}</span>
            {option.hasError && <StatusDot status="error" size="small" />}
          </Button>
        )
      )}
    </div>
  )
}

function CatalogState({
  query,
  loadingLabel,
  errorLabel,
  retryLabel,
  loadMoreLabel,
}: {
  query: {
    isPending: boolean
    isError: boolean
    isFetching: boolean
    isPlaceholderData: boolean
    hasNextPage: boolean
    isFetchingNextPage: boolean
    refetch: () => Promise<unknown>
    fetchNextPage: () => Promise<unknown>
  }
  loadingLabel: string
  errorLabel: string
  retryLabel: string
  loadMoreLabel: string
}) {
  return (
    <>
      {query.isPending && (
        <div className="space-y-1">
          <span className="sr-only">{loadingLabel}</span>
          {Array.from({ length: 3 }, (_, index) => (
            <div
              key={index}
              aria-hidden
              className="flex h-13 items-center gap-2.5 motion-safe:animate-pulse"
            >
              <span className="size-4 rounded-sm bg-background-section" />
              <div className="flex-1 space-y-1.5">
                <span className="block h-3.5 w-1/2 rounded bg-background-section" />
                <span className="block h-2.5 w-3/4 rounded bg-background-section" />
              </div>
            </div>
          ))}
        </div>
      )}
      {query.isError && (
        <div role="alert" className="space-y-2 py-3 system-xs-regular text-text-destructive">
          <p>{errorLabel}</p>
          <Button size="small" onClick={() => void query.refetch()} loading={query.isFetching}>
            {retryLabel}
          </Button>
        </div>
      )}
      {query.hasNextPage && !query.isPlaceholderData && (
        <div className="pt-2">
          <Button
            size="small"
            className="w-full"
            onClick={() => void query.fetchNextPage()}
            loading={query.isFetchingNextPage}
          >
            {loadMoreLabel}
          </Button>
        </div>
      )}
    </>
  )
}

/** Add-only picker: keeps only incremental selections in state; catalog names, descriptions, and permissions derive live from queries. */
function AgentKnowledgeRetrievalForm({
  initialBindings,
  knowledgeFsEnabled,
  onConfirm,
  filterRef,
}: ContentProps & { filterRef: RefObject<HTMLInputElement | null> }) {
  const { t } = useTranslation(['agentV2', 'appDebug', 'knowledgeSpace'])
  const { t: tc } = useTranslation(['common'])
  const spacesHeadingId = useId()
  const classicHeadingId = useId()
  const [searchQuery, setSearchQuery] = useState('')
  const debouncedKeyword = useDebounce(searchQuery.trim(), { wait: 300 })
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('all')
  const [selectedSpaces, setSelectedSpaces] = useState<SelectedSpaceEntry[]>([])
  const [reboundMissing, setReboundMissing] = useState<Record<string, AgentKnowledgeRetrievalItem>>(
    {},
  )
  const [addedClassic, setAddedClassic] = useState<AgentKnowledgeRetrievalItem[]>([])
  const [settingsDialog] = useState(() => createDialogHandle<SettingsDialogPayload>())
  const [showSubmitError, setShowSubmitError] = useState(false)
  const validationMessage = useKnowledgeValidationMessage()
  const queryClient = useQueryClient()

  const classic = useClassicKnowledgeCatalog({
    initialBindings,
    addedClassic,
    keyword: debouncedKeyword,
  })
  const spacesQuery = useInfiniteQuery(
    consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      enabled: knowledgeFsEnabled,
      input: (pageParam) => ({
        query: {
          limit: 50,
          page: pageParam,
          ...(debouncedKeyword ? { query: debouncedKeyword } : {}),
        },
      }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
      placeholderData: keepPreviousDataForKey(
        consoleQuery.knowledgeFs.spaces.get.key({ type: 'infinite' }),
      ),
      meta: { errorToast: false },
    }),
  )
  const spaces = knowledgeFsEnabled
    ? (spacesQuery.data?.pages.flatMap((page) => page.data) ?? [])
    : []
  const spacesById = new Map(spaces.map((space) => [space.control_space_id, space]))
  const fallbackName = t(($) => $['agentDetail.configure.knowledgeFs.title'])
  const spaceName = (space?: KnowledgeFsSpaceListItemResponse) =>
    space?.technical_summary?.name || fallbackName

  const existingActiveIds = new Set(
    initialBindings.filter((item) => !item.isMissing).map((item) => item.id),
  )
  const existingActiveSpaceIds = new Set(
    initialBindings.flatMap((item) =>
      item.controlSpaceId && !item.isMissing ? [item.controlSpaceId] : [],
    ),
  )
  const importedMissingSpaceIds = new Set(
    initialBindings.flatMap((item) =>
      item.controlSpaceId && item.isMissing ? [item.controlSpaceId] : [],
    ),
  )

  const resolveSpaceItem = (entry: SelectedSpaceEntry): AgentKnowledgeRetrievalItem => {
    const liveSpace = spacesById.get(entry.controlSpaceId)
    return {
      id: entry.id,
      controlSpaceId: entry.controlSpaceId,
      name:
        entry.customName ?? (liveSpace ? spaceName(liveSpace).slice(0, 120) : entry.snapshotName),
      description:
        entry.customDescription ??
        (liveSpace
          ? (liveSpace.technical_summary?.description?.slice(0, 2000) ?? '')
          : entry.snapshotDescription),
      isMissing: false,
    }
  }

  // Derive the merged commit list and pending additions from props + minimal incremental state + live queries.
  const nextInitialBindings = initialBindings.map((item) => reboundMissing[item.id] ?? item)
  const pendingSpaces = selectedSpaces.map(resolveSpaceItem)
  const pendingRebounds = Object.values(reboundMissing)
  const pendingItems: AgentKnowledgeRetrievalItem[] = [
    ...pendingRebounds,
    ...pendingSpaces,
    ...addedClassic,
  ]
  const allBindingsForSubmit = [...nextInitialBindings, ...pendingSpaces, ...addedClassic]

  const isPendingSpaceUnavailable = (item: AgentKnowledgeRetrievalItem) => {
    if (!item.controlSpaceId) return false
    if (item.isMissing) return true
    // Pick the freshest cached snapshot across all space queries so an older search cache cannot mask revoked permissions.
    let latestSpace: KnowledgeFsSpaceListItemResponse | undefined
    let latestUpdatedAt = -1
    for (const [queryKey, data] of queryClient.getQueriesData<{
      pages?: Array<{ data?: KnowledgeFsSpaceListItemResponse[] }>
    }>({ queryKey: consoleQuery.knowledgeFs.spaces.get.key({ type: 'infinite' }) })) {
      const updatedAt = queryClient.getQueryState(queryKey)?.dataUpdatedAt ?? 0
      if (updatedAt < latestUpdatedAt) continue
      const match = data?.pages
        ?.flatMap((page) => page.data ?? [])
        .find((space) => space.control_space_id === item.controlSpaceId)
      if (match) {
        latestSpace = match
        latestUpdatedAt = updatedAt
      }
    }
    if (latestSpace) return !canBindSpace(latestSpace)
    return isSpaceUnavailable({
      item,
      spacesById,
      query: spacesQuery,
      isFiltered: Boolean(debouncedKeyword),
    })
  }

  const spaceCount = allBindingsForSubmit.filter((item) => item.controlSpaceId).length
  const pendingForValidation = pendingItems.map((item) =>
    isPendingSpaceUnavailable(item) ? { ...item, isMissing: true } : item,
  )
  const validation = validateKnowledgeRetrievals(pendingForValidation, allBindingsForSubmit)

  const pendingById = new Map(pendingItems.map((item) => [item.id, item]))
  const pendingBySpaceId = new Map(
    pendingItems.flatMap((item) =>
      item.controlSpaceId ? [[item.controlSpaceId, item] as const] : [],
    ),
  )

  const spaceOptions: PickerOption[] = []
  const seenSpaceIds = new Set<string>()
  for (const space of spaces) {
    if (!canBindSpace(space)) continue
    seenSpaceIds.add(space.control_space_id)
    const alreadyAdded = existingActiveSpaceIds.has(space.control_space_id)
    const isImportedMissing = importedMissingSpaceIds.has(space.control_space_id)
    const pendingItem = alreadyAdded ? undefined : pendingBySpaceId.get(space.control_space_id)
    const checked = alreadyAdded || Boolean(pendingItem)
    spaceOptions.push({
      key: `space:${space.control_space_id}`,
      sourceKind: 'space',
      sourceId: space.control_space_id,
      pendingItem,
      name: pendingItem?.name || spaceName(space),
      description: pendingItem?.description ?? space.technical_summary?.description,
      checked,
      alreadyAdded,
      disabled:
        alreadyAdded ||
        spacesQuery.isPlaceholderData ||
        (!checked && !isImportedMissing && spaceCount >= MAX_SPACE_BINDINGS),
      hasError: Boolean(showSubmitError && pendingItem && validation.byId[pendingItem.id]),
    })
  }
  // Keep a pending space visible if permissions were revoked after it was ticked so the user can untick it.
  for (const item of pendingItems) {
    if (
      !item.controlSpaceId ||
      seenSpaceIds.has(item.controlSpaceId) ||
      !isPendingSpaceUnavailable(item)
    )
      continue
    seenSpaceIds.add(item.controlSpaceId)
    spaceOptions.push({
      key: `space:${item.controlSpaceId}`,
      sourceKind: 'space',
      sourceId: item.controlSpaceId,
      pendingItem: item,
      name: item.name || fallbackName,
      description: t(($) => $['agentDetail.configure.knowledgeFs.unavailable']),
      checked: true,
      alreadyAdded: false,
      disabled: false,
      hasError: Boolean(showSubmitError && validation.byId[item.id]),
    })
  }

  const classicOptions: PickerOption[] = classic.entries.map((entry): PickerOption => {
    if (entry.kind === 'binding') {
      const name = entry.item.name || entry.item.id
      const alreadyAdded = existingActiveIds.has(entry.item.id)
      const pendingItem = pendingById.get(entry.item.id)
      const checked = alreadyAdded || Boolean(pendingItem)
      return {
        key: entry.rowKey,
        sourceKind: 'binding',
        sourceId: entry.item.id,
        pendingItem,
        name,
        description: entry.item.description,
        checked,
        alreadyAdded,
        disabled: alreadyAdded || classic.query.isPlaceholderData,
        hasError: Boolean(showSubmitError && pendingItem && validation.byId[pendingItem.id]),
      }
    }
    return {
      key: entry.rowKey,
      sourceKind: 'dataset',
      sourceId: entry.dataset.id,
      dataset: entry.dataset,
      name: entry.dataset.name,
      description: entry.dataset.description,
      checked: false,
      alreadyAdded: false,
      disabled: !entry.dataset.embedding_available || classic.query.isPlaceholderData,
      hasError: false,
    }
  })

  const effectiveFilter: SourceFilter = knowledgeFsEnabled ? sourceFilter : 'classic'
  const showSpaces = knowledgeFsEnabled && effectiveFilter !== 'classic'
  const showClassic = effectiveFilter !== 'spaces'

  const toggleOption = (option: PickerOption, nextChecked: boolean) => {
    if (option.alreadyAdded || option.disabled) return
    if (!nextChecked && pendingItems.length <= 1) setShowSubmitError(false)

    if (option.sourceKind === 'space') {
      const importedMissing = initialBindings.find(
        (item) => item.controlSpaceId === option.sourceId && item.isMissing,
      )
      if (importedMissing) {
        setReboundMissing((current) => {
          if (!nextChecked) {
            const { [importedMissing.id]: _, ...rest } = current
            return rest
          }
          return { ...current, [importedMissing.id]: { ...importedMissing, isMissing: false } }
        })
        return
      }
      if (!nextChecked) {
        setSelectedSpaces((current) =>
          current.filter((entry) => entry.controlSpaceId !== option.sourceId),
        )
        return
      }
      const space = spacesById.get(option.sourceId)
      if (!space || !canBindSpace(space) || spaceCount >= MAX_SPACE_BINDINGS) return
      const liveTitle = spaceName(space).slice(0, 120)
      const normalizedTitle = liveTitle.trim().toLowerCase()
      const hasCollision = allBindingsForSubmit.some(
        (item) =>
          item.name?.trim().toLowerCase() === normalizedTitle ||
          item.id.toLowerCase() === normalizedTitle,
      )
      setSelectedSpaces((current) => {
        if (current.some((entry) => entry.controlSpaceId === option.sourceId)) return current
        return [
          ...current,
          {
            id: uuid4(),
            controlSpaceId: option.sourceId,
            customName: hasCollision
              ? `${liveTitle.slice(0, 109)} (${option.sourceId.slice(0, 8)})`
              : undefined,
            snapshotName: liveTitle,
            snapshotDescription: space.technical_summary?.description?.slice(0, 2000) ?? '',
          },
        ]
      })
      return
    }

    if (option.sourceKind === 'binding') {
      if (!nextChecked)
        setAddedClassic((current) => current.filter((item) => item.id !== option.sourceId))
      return
    }

    if (!nextChecked || !option.dataset) return
    setAddedClassic((current) => [
      ...current,
      createClassicBinding(option.dataset!, allBindingsForSubmit),
    ])
  }

  const updatePendingItem = (updated: AgentKnowledgeRetrievalItem) => {
    if (reboundMissing[updated.id]) {
      setReboundMissing((current) => ({ ...current, [updated.id]: updated }))
      return
    }
    if (updated.controlSpaceId) {
      setSelectedSpaces((current) =>
        current.map((entry) =>
          entry.id === updated.id
            ? {
                ...entry,
                customName: updated.name,
                customDescription: updated.description,
              }
            : entry,
        ),
      )
      return
    }
    setAddedClassic((current) => current.map((item) => (item.id === updated.id ? updated : item)))
  }

  const submitErrorText =
    showSubmitError && validation.firstIssue
      ? validationMessage(validation.firstIssue.code)
      : undefined
  const showSpacesBlock =
    showSpaces &&
    (spaceOptions.length > 0 ||
      spacesQuery.isPending ||
      spacesQuery.isError ||
      (spacesQuery.hasNextPage && !spacesQuery.isPlaceholderData))
  const showClassicBlock =
    showClassic &&
    (classicOptions.length > 0 ||
      classic.query.isPending ||
      classic.query.isError ||
      (classic.query.hasNextPage && !classic.query.isPlaceholderData))
  const isEmptyList =
    (!showSpaces ||
      (!spacesQuery.isPending && !spacesQuery.isError && spaceOptions.length === 0)) &&
    (!showClassic ||
      (!classic.query.isPending && !classic.query.isError && classicOptions.length === 0))

  return (
    <>
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['agentDetail.configure.knowledgeRetrieval.dialog.title'])}
        </DialogTitle>
        <DialogDescription>
          {t(($) => $['agentDetail.configure.knowledgeRetrieval.empty.description'])}
        </DialogDescription>
        <DialogHeaderCloseButton aria-label={tc(($) => $['operation.close'])} />
      </DialogHeader>

      {/* Filter controls stay outside <form> so Enter in SearchInput never submits the Add form. */}
      <div
        role="search"
        className="shrink-0 space-y-2.5 border-b-[0.5px] border-divider-subtle px-6 pb-3"
      >
        <SearchInput ref={filterRef} value={searchQuery} onValueChange={setSearchQuery} />

        {knowledgeFsEnabled && (
          <SegmentedControl<SourceFilter>
            className="w-full"
            value={sourceFilter}
            onValueChange={(next) => {
              if (next) startTransition(() => setSourceFilter(next))
            }}
          >
            <SegmentedControlItem value="all" className="flex-1">
              {t(($) => $['agentDetail.configure.knowledgeRetrieval.dialog.filter.all'])}
            </SegmentedControlItem>
            <SegmentedControlItem value="spaces" className="flex-1">
              {t(($) => $['view.agent'], { ns: 'knowledgeSpace' })}
            </SegmentedControlItem>
            <SegmentedControlItem value="classic" className="flex-1">
              {t(($) => $['view.classic'], { ns: 'knowledgeSpace' })}
            </SegmentedControlItem>
          </SegmentedControl>
        )}
      </div>

      <form
        noValidate
        className="contents"
        onSubmit={(event) => {
          event.preventDefault()
          if (pendingItems.length === 0) return
          if (validation.isValid) {
            onConfirm(allBindingsForSubmit)
            return
          }
          setShowSubmitError(true)
          if (validation.firstIssue && validation.firstIssue.code !== 'space_unavailable') {
            const invalidItem = pendingById.get(validation.firstIssue.itemId)
            if (invalidItem)
              settingsDialog.openWithPayload({ item: invalidItem, initialShowErrors: true })
          }
        }}
      >
        <DialogBody>
          <div className="space-y-4">
            {knowledgeFsEnabled && allBindingsForSubmit.some((item) => item.isMissing) && (
              <Alert type="warning">
                <AlertDescription>
                  {t(($) => $['agentDetail.configure.knowledgeFs.rebind'])}
                </AlertDescription>
              </Alert>
            )}

            {showSpacesBlock && (
              <div
                role="group"
                aria-labelledby={spacesHeadingId}
                className={cn(spacesQuery.isPlaceholderData && 'opacity-60')}
              >
                <div className="flex items-center justify-between gap-2 pb-1.5 system-xs-medium text-text-tertiary">
                  <span id={spacesHeadingId}>
                    {t(($) => $['agentDetail.configure.knowledgeFs.title'])}
                  </span>
                  <span aria-hidden className="tabular-nums">
                    {spaceCount}/{MAX_SPACE_BINDINGS}
                  </span>
                  <span className="sr-only">
                    {t(($) => $['agentDetail.configure.knowledgeFs.select'])}
                  </span>
                </div>
                {spaceOptions.length > 0 && (
                  <div className="space-y-0.5">
                    {spaceOptions.map((option) => (
                      <KnowledgePickerRow
                        key={option.key}
                        option={option}
                        onToggle={(checked) => toggleOption(option, checked)}
                        onOpenSettings={
                          option.pendingItem
                            ? () =>
                                settingsDialog.openWithPayload({
                                  item: option.pendingItem!,
                                  initialShowErrors: option.hasError,
                                })
                            : undefined
                        }
                      />
                    ))}
                  </div>
                )}
                <CatalogState
                  query={spacesQuery}
                  loadingLabel={t(($) => $['agentDetail.configure.knowledgeFs.loading'])}
                  errorLabel={t(($) => $['agentDetail.configure.knowledgeFs.loadError'])}
                  retryLabel={t(($) => $['agentDetail.configure.knowledgeFs.retry'])}
                  loadMoreLabel={t(($) => $['agentDetail.configure.knowledgeFs.loadMore'])}
                />
              </div>
            )}

            {showClassicBlock && (
              <div
                role="group"
                aria-labelledby={knowledgeFsEnabled ? classicHeadingId : undefined}
                className={cn(classic.query.isPlaceholderData && 'opacity-60')}
              >
                {knowledgeFsEnabled && (
                  <div id={classicHeadingId} className="pb-1.5 system-xs-medium text-text-tertiary">
                    {t(($) => $['view.classic'], { ns: 'knowledgeSpace' })}
                  </div>
                )}
                {classicOptions.length > 0 && (
                  <div className="space-y-0.5">
                    {classicOptions.map((option) => (
                      <KnowledgePickerRow
                        key={option.key}
                        option={option}
                        onToggle={(checked) => toggleOption(option, checked)}
                        onOpenSettings={
                          option.pendingItem
                            ? () =>
                                settingsDialog.openWithPayload({
                                  item: option.pendingItem!,
                                  initialShowErrors: option.hasError,
                                })
                            : undefined
                        }
                      />
                    ))}
                  </div>
                )}
                <CatalogState
                  query={classic.query}
                  loadingLabel={tc(($) => $.loading)}
                  errorLabel={tc(($) => $.error)}
                  retryLabel={tc(($) => $['operation.retry'])}
                  loadMoreLabel={t(($) => $.loadMore, { ns: 'knowledgeSpace' })}
                />
              </div>
            )}

            {isEmptyList && (
              <div className="px-4 py-12 text-center system-sm-regular text-text-tertiary">
                {knowledgeFsEnabled && showSpaces
                  ? t(($) => $['agentDetail.configure.knowledgeFs.empty'])
                  : t(($) => $['feature.dataSet.noDataSet'], { ns: 'appDebug' })}
              </div>
            )}
          </div>
        </DialogBody>

        <DialogFooter>
          {submitErrorText ? (
            <p
              role="alert"
              className="me-auto flex min-w-0 items-center gap-1.5 system-xs-medium text-text-destructive"
            >
              <span aria-hidden className="i-ri-error-warning-fill size-3.5 shrink-0" />
              <span className="min-w-0 truncate" title={submitErrorText}>
                {submitErrorText}
              </span>
            </p>
          ) : (
            <span
              role="status"
              className="me-auto system-xs-medium text-text-tertiary tabular-nums"
            >
              {pendingItems.length} {t(($) => $['feature.dataSet.selected'], { ns: 'appDebug' })}
            </span>
          )}
          <DialogClose render={<Button type="button" />}>
            {tc(($) => $['operation.cancel'])}
          </DialogClose>
          <Button type="submit" variant="primary" disabled={pendingItems.length === 0}>
            {tc(($) => $['operation.add'])}
          </Button>
        </DialogFooter>
      </form>

      {/* Nested settings dialog: keeps picker scroll, search query, and return-focus intact via Base UI stacking. */}
      <Dialog handle={settingsDialog} disablePointerDismissal>
        {({ payload }) =>
          payload && (
            <AgentKnowledgeSettingsDialogContent
              item={payload.item}
              allBindings={allBindingsForSubmit}
              unavailable={isPendingSpaceUnavailable(payload.item)}
              initialShowErrors={payload.initialShowErrors}
              onSave={(updated) => {
                updatePendingItem(updated)
                settingsDialog.close()
              }}
            />
          )
        }
      </Dialog>
    </>
  )
}

/** Add-only knowledge picker content; caller composes `<Dialog handle={...}>`. */
export function AgentKnowledgeRetrievalDialogContent({
  initialBindings,
  knowledgeFsEnabled,
  onConfirm,
}: ContentProps) {
  const filterRef = useRef<HTMLInputElement>(null)

  return (
    /* A fixed height keeps the centered dialog still while knowledge is ticked;
       growing would re-center it and slide the list under the pointer. */
    <DialogContent initialFocus={filterRef} className="h-160 max-h-[82dvh] w-xl overflow-hidden">
      <AgentKnowledgeRetrievalForm
        initialBindings={initialBindings}
        knowledgeFsEnabled={knowledgeFsEnabled}
        filterRef={filterRef}
        onConfirm={onConfirm}
      />
    </DialogContent>
  )
}
