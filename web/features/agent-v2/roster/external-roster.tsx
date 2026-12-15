'use client'

import type { GetExternalAgentsData } from '@dify/contracts/api/console/external-agents/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type {
  ExternalAgentConfirmationRequest,
  ExternalAgentEditRequest,
} from './components/external-agent-actions'
import type { ExternalAgentGuideEntryPoint } from './external-agent-guide/analytics'
import type { ExternalAgentGuideConnection } from './external-agent-guide/dialog'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import { useQueryStates } from 'nuqs'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { currentWorkspaceAtom, currentWorkspaceLoadingAtom } from '@/context/workspace-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { toExternalAgentListItem } from '@/features/agent-v2/external-agent/model'
import { TagFilter } from '@/features/tag-management/tag-filter'
import { TagManagementDialogContent } from '@/features/tag-management/tag-management-dialog'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus, isTransientHttpError } from '@/service/http-error'
import { AgentRosterSkeleton } from './components/agent-roster-skeleton'
import {
  ConnectExternalAgent,
  ConnectExternalAgentTrigger,
} from './components/connect-external-agent'
import {
  ExternalAgentConfirmationContent,
  ExternalAgentEditDialogContent,
} from './components/external-agent-actions'
import { ExternalAgentList } from './components/external-agent-list'
import { ExternalAgentGuideDialogContent } from './external-agent-guide/dialog'
import { externalRosterQueryParsers, rosterGuideQueryParsers } from './query-params'

const EMPTY_STATUS_COUNTS = {
  enabled_count: 0,
  disabled_count: 0,
} as const

type ExternalRosterProps = {
  guideDialog: DialogHandle<ExternalAgentGuideEntryPoint>
}

export function ExternalRoster({ guideDialog }: ExternalRosterProps) {
  const workspace = useAtomValue(currentWorkspaceAtom)
  return <ExternalRosterSession key={workspace.id} guideDialog={guideDialog} />
}

function ExternalRosterSession({ guideDialog }: ExternalRosterProps) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const queryClient = useQueryClient()
  const workspace = useAtomValue(currentWorkspaceAtom)
  const workspaceLoading = useAtomValue(currentWorkspaceLoadingAtom)
  const profile = useQuery(userProfileQueryOptions())
  const canManage = !workspaceLoading && (workspace.role === 'owner' || workspace.role === 'admin')
  const canReadDetails = !workspaceLoading && (canManage || workspace.role === 'editor')
  const [editDialog] = useState(() => createDialogHandle<ExternalAgentEditRequest>())
  const [confirmation] = useState(() => createAlertDialogHandle<ExternalAgentConfirmationRequest>())
  const [connectDialog] = useState(() => createDialogHandle())
  const connectTriggerId = useId()
  const connectAfterGuideRef = useRef(false)
  const update = useMutation(
    consoleQuery.externalAgents.byAgentId.info.patch.mutationOptions({
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const toggle = useMutation(
    consoleQuery.externalAgents.byAgentId.enabled.put.mutationOptions({
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const deletion = useMutation(
    consoleQuery.externalAgents.byAgentId.delete.mutationOptions({
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const searchRef = useRef<HTMLInputElement>(null)
  const editFocusRef = useRef<ExternalAgentEditRequest | null>(null)
  const confirmationFocusRef = useRef<ExternalAgentEditRequest | null>(null)
  const allStatusRef = useRef<HTMLButtonElement>(null)
  const viewportRef = useRef<HTMLDivElement>(null)
  const [tagManagementDialog] = useState(() => createDialogHandle())
  const sortLabelId = useId()
  const [filters, setFilters] = useQueryStates(externalRosterQueryParsers)
  const [guideQuery, setGuideQuery] = useQueryStates(rosterGuideQueryParsers)
  useEffect(() => {
    if (guideQuery.guide === null || workspaceLoading) return
    if (guideQuery.guide) guideDialog.openWithPayload('notification')
    void setGuideQuery({ guide: null })
  }, [guideQuery.guide, workspaceLoading, guideDialog, setGuideQuery])
  const urlTagIds = filters.external_tag_ids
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
    void setFilters({ external_tag_ids: tagIds })
  }, [tagIds, urlTagIds, setFilters])
  const trimmedKeyword = filters.external_keyword.trim().slice(0, 255)
  const delayedKeyword = useDebouncedValue(trimmedKeyword, 300)
  const keyword = trimmedKeyword ? delayedKeyword : ''
  const capabilities = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions({
      meta: { errorToast: false },
      retry: false,
    }),
  )
  const sortBy = filters.external_sort_by === 'last_modified' ? 'updated_at' : 'created_at'
  const sortOrder = filters.external_sort_by === 'earliest_created' ? 'asc' : 'desc'
  const firstUnfilteredPage = {
    page: 1,
    limit: 20,
    connected_by_me: false,
    sort_by: sortBy,
    sort_order: sortOrder,
  } satisfies NonNullable<GetExternalAgentsData['query']>
  const rosterQueryInput = (
    page: number,
    selectedTagIds: string[],
  ): Pick<GetExternalAgentsData, 'query'> => ({
    query: {
      ...firstUnfilteredPage,
      page,
      ...(keyword ? { keyword } : {}),
      ...(selectedTagIds.length ? { tag_ids: selectedTagIds } : {}),
      connected_by_me: filters.external_connected_by_me,
      ...(filters.external_status === 'all'
        ? {}
        : { enabled: filters.external_status === 'enabled' }),
    },
  })
  const resetRosterPagination = (input: ReturnType<typeof rosterQueryInput>) => {
    queryClient.removeQueries({
      queryKey: consoleQuery.externalAgents.get.key({ type: 'infinite', input }),
      exact: true,
      type: 'inactive',
    })
    viewportRef.current?.scrollTo({ top: 0 })
  }
  const listOptions = consoleQuery.externalAgents.get.infiniteOptions({
    input: (page) => rosterQueryInput(Number(page), tagIds),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page * last.limit < last.total ? last.page + 1 : undefined),
    enabled: !workspaceLoading,
    meta: { errorToast: false },
    retry: false,
  })
  const list = useInfiniteQuery({ ...listOptions, placeholderData: keepPreviousData })
  const accessDenied =
    getHttpErrorStatus(capabilities.error) === 403 || getHttpErrorStatus(list.error) === 403
  const executionEnabled = capabilities.data?.enabled === true
  const guideConnection: ExternalAgentGuideConnection = !canManage
    ? 'admin_required'
    : capabilities.data?.enabled === false
      ? 'execution_disabled'
      : !accessDenied && executionEnabled
        ? 'available'
        : 'unavailable'
  const guide = (
    <Dialog
      handle={guideDialog}
      onOpenChange={(open) => {
        if (open) connectAfterGuideRef.current = false
      }}
      onOpenChangeComplete={(open) => {
        if (!open && connectAfterGuideRef.current) connectDialog.open(connectTriggerId)
      }}
    >
      {({ payload }) =>
        payload && (
          <ExternalAgentGuideDialogContent
            entryPoint={payload}
            connection={guideConnection}
            onConnect={() => {
              connectAfterGuideRef.current = true
              guideDialog.close()
            }}
            onClose={() => guideDialog.close()}
            finalFocus={() => !connectAfterGuideRef.current}
          />
        )
      }
    </Dialog>
  )
  const requestError = capabilities.isError ? capabilities : list.isError ? list : undefined
  const canRetry =
    getHttpErrorStatus(requestError?.error) === undefined ||
    isTransientHttpError(requestError?.error)
  function restoreRemovedOpener(request: ExternalAgentEditRequest) {
    // The updated query cache is authoritative before React commits the removed card.
    const currentList = queryClient.getQueryData(listOptions.queryKey)
    if (
      currentList?.pages.some((page) => page.items.some((asset) => asset.id === request.agent.key))
    )
      return
    requestAnimationFrame(() => {
      if (editDialog.isOpen || confirmation.isOpen) return
      const target =
        request.adjacentFocusTargets.find((element) => element.isConnected) ?? searchRef.current
      target?.focus({ preventScroll: true })
    })
  }
  const counts = list.data?.pages[0] ?? EMPTY_STATUS_COUNTS
  const agents =
    list.data?.pages.flatMap((page) =>
      page.items.map((asset) => toExternalAgentListItem(asset, profile.data?.profile.id)),
    ) ?? []
  const statusOptions = [
    { value: 'all', label: t(($) => $['roster.filters.all']) },
    {
      value: 'enabled',
      label: t(($) => $['external.filters.enabled']),
      count: counts.enabled_count,
    },
    {
      value: 'disabled',
      label: t(($) => $['external.filters.disabled']),
      count: counts.disabled_count,
    },
  ] as const
  const sortOptions = [
    { value: 'last_modified', label: t(($) => $['roster.sort.lastModified']) },
    { value: 'recently_created', label: t(($) => $['roster.sort.recentlyCreated']) },
    { value: 'earliest_created', label: t(($) => $['roster.sort.earliestCreated']) },
  ] as const
  return (
    <>
      {accessDenied ? (
        <div className="px-2 py-2 sm:px-8">
          <Alert type="error">
            <AlertTitle>{t(($) => $['external.list.noAccess'])}</AlertTitle>
          </Alert>
        </div>
      ) : (
        <>
          <div className="flex shrink-0 flex-wrap items-center gap-2 px-2 pt-3.5 pb-2 sm:px-8">
            <SegmentedControl
              aria-label={t(($) => $['external.filters.label'])}
              value={filters.external_status}
              onValueChange={(value) => void setFilters({ external_status: value })}
              className="shrink-0"
            >
              {statusOptions.map((option) => (
                <SegmentedControlItem
                  key={option.value}
                  ref={option.value === 'all' ? allStatusRef : undefined}
                  value={option.value}
                  className="gap-1 data-checked:text-text-secondary"
                >
                  <span>{option.label}</span>
                  {'count' in option && <Badge size="xs">{option.count}</Badge>}
                </SegmentedControlItem>
              ))}
            </SegmentedControl>
            <SearchInput
              ref={searchRef}
              aria-label={t(($) => $['roster.searchLabel'])}
              placeholder={t(($) => $['external.searchPlaceholder'])}
              value={filters.external_keyword}
              onValueChange={(value) => void setFilters({ external_keyword: value })}
              className="h-8 w-full min-w-0 sm:w-50"
            />
            <div aria-hidden className="hidden h-4 shrink-0 px-1 sm:flex">
              <div className="h-full w-px bg-divider-regular" />
            </div>
            <label className="flex h-8 shrink-0 cursor-pointer items-center gap-1 rounded-lg bg-components-input-bg-normal px-2 py-1 whitespace-nowrap">
              <Checkbox
                checked={filters.external_connected_by_me}
                onCheckedChange={(checked) =>
                  void setFilters({ external_connected_by_me: checked === true })
                }
              />
              <span className="p-1 system-sm-regular text-text-tertiary">
                {t(($) => $['external.filters.connectedByMe'])}
              </span>
            </label>
            <TagFilter
              type="agent"
              value={tagIds}
              onChange={(nextIds) => {
                resetRosterPagination(rosterQueryInput(1, nextIds))
                void setFilters({ external_tag_ids: nextIds })
              }}
              onOpenTagManagement={() => tagManagementDialog.open(null)}
            />
            <div className="ms-auto flex flex-wrap items-center justify-end gap-2">
              <Select
                items={sortOptions}
                value={filters.external_sort_by}
                onValueChange={(value) => {
                  if (value !== null) void setFilters({ external_sort_by: value })
                }}
              >
                <SelectTrigger aria-labelledby={sortLabelId} className="w-auto max-w-45 min-w-0">
                  <span className="flex min-w-0 grow items-center gap-1 whitespace-nowrap">
                    <span
                      id={sortLabelId}
                      aria-hidden
                      className="shrink-0 font-normal text-text-tertiary"
                    >
                      {t(($) => $['roster.sort.label'])}
                    </span>
                    <SelectValue className="font-medium text-text-secondary" />
                  </span>
                  <SelectIcon />
                </SelectTrigger>
                <SelectContent>
                  {sortOptions.map((option) => (
                    <SelectItem key={option.value} value={option.value}>
                      <SelectItemText>{option.label}</SelectItemText>
                      <SelectItemIndicator />
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {canManage && (
                <ConnectExternalAgentTrigger
                  handle={connectDialog}
                  id={connectTriggerId}
                  disabled={!executionEnabled}
                />
              )}
            </div>
          </div>
          {capabilities.data?.enabled === false && (
            <div className="px-2 pb-2 sm:px-8">
              <Alert type="warning">
                <AlertTitle>{t(($) => $['external.api.executionDisabled'])}</AlertTitle>
              </Alert>
            </div>
          )}
          <div className="flex min-h-0 flex-1 flex-col max-md:min-h-64">
            {requestError && (
              <div className="px-2 py-2 sm:px-8">
                <Alert type="error">
                  <AlertTitle>
                    {canRetry
                      ? t(($) => $['roster.loadingError'])
                      : t(($) => $['errorBoundary.title'], { ns: 'common' })}
                  </AlertTitle>
                  {canRetry && (
                    <AlertActions>
                      <Button
                        variant="secondary"
                        size="small"
                        loading={requestError.isFetching}
                        onClick={() =>
                          void (requestError === list && list.isFetchNextPageError
                            ? list.fetchNextPage()
                            : requestError.refetch())
                        }
                      >
                        {t(($) => $['operation.retry'], { ns: 'common' })}
                      </Button>
                    </AlertActions>
                  )}
                </Alert>
              </div>
            )}
            {capabilities.isLoadingError || list.isLoadingError ? null : capabilities.isPending ||
              list.isPending ? (
              <AgentRosterSkeleton className="px-2 pt-2 sm:px-8" />
            ) : (
              <div className="min-h-0 flex-1">
                <ExternalAgentList
                  agents={agents}
                  canReadDetails={canReadDetails}
                  viewportRef={viewportRef}
                  onOpenTagManagement={() => tagManagementDialog.open(null)}
                  emptyActions={
                    <>
                      <DialogTrigger
                        handle={guideDialog}
                        payload="empty_state"
                        render={<Button variant="secondary" />}
                      >
                        <span aria-hidden className="i-ri-compass-3-line size-4" />
                        {t(($) => $['external.guide.open'])}
                      </DialogTrigger>
                      {canManage && (
                        <ConnectExternalAgentTrigger
                          handle={connectDialog}
                          disabled={!executionEnabled}
                        />
                      )}
                    </>
                  }
                  editDialog={canManage ? editDialog : undefined}
                  confirmation={canManage ? confirmation : undefined}
                  onClearFilters={() => {
                    resetRosterPagination({ query: firstUnfilteredPage })
                    void setFilters({
                      external_keyword: '',
                      external_tag_ids: [],
                      external_status: 'all',
                      external_connected_by_me: false,
                    })
                    allStatusRef.current?.focus()
                  }}
                  filtered={Boolean(
                    keyword ||
                    tagIds.length ||
                    filters.external_status !== 'all' ||
                    filters.external_connected_by_me,
                  )}
                />
              </div>
            )}
            {list.hasNextPage && !list.isFetchNextPageError && (
              <div className="flex shrink-0 justify-center py-2">
                <Button
                  variant="secondary"
                  loading={list.isFetchingNextPage}
                  onClick={() => void list.fetchNextPage()}
                >
                  {t(($) => $['roster.loadMore'])}
                </Button>
              </div>
            )}
          </div>
          <Dialog
            handle={editDialog}
            disablePointerDismissal
            onOpenChange={(open, details) => {
              if (!open && update.isPending && details.reason !== 'imperative-action')
                details.cancel()
            }}
            onOpenChangeComplete={(open) => {
              if (!open) {
                update.reset()
                const request = editFocusRef.current
                editFocusRef.current = null
                if (request) restoreRemovedOpener(request)
              }
            }}
          >
            {({ payload }) =>
              payload && (
                <ExternalAgentEditDialogContent
                  agent={payload.agent}
                  pending={update.isPending}
                  error={update.error}
                  onReset={update.reset}
                  onSubmit={(input) =>
                    update.mutate(input, {
                      onSuccess: () => {
                        editFocusRef.current = payload
                        editDialog.close()
                      },
                    })
                  }
                />
              )
            }
          </Dialog>
          <AlertDialog
            handle={confirmation}
            onOpenChange={(open, details) => {
              if (
                !open &&
                (toggle.isPending || deletion.isPending) &&
                details.reason !== 'imperative-action'
              )
                details.cancel()
            }}
            onOpenChangeComplete={(open) => {
              if (!open) {
                toggle.reset()
                deletion.reset()
                const request = confirmationFocusRef.current
                confirmationFocusRef.current = null
                if (request) restoreRemovedOpener(request)
              }
            }}
          >
            {({ payload }) =>
              payload && (
                <ExternalAgentConfirmationContent
                  request={payload}
                  pending={toggle.isPending || deletion.isPending}
                  error={payload.kind === 'delete' ? deletion.error : toggle.error}
                  fallbackFocus={searchRef}
                  onPauseInstead={() =>
                    confirmation.openWithPayload({ ...payload, kind: 'toggle' })
                  }
                  onConfirm={() => {
                    if (payload.kind === 'delete')
                      deletion.mutate(
                        { params: { agent_id: payload.agent.key } },
                        {
                          onSuccess: () => {
                            confirmationFocusRef.current = payload
                            confirmation.close()
                          },
                        },
                      )
                    else
                      toggle.mutate(
                        {
                          params: { agent_id: payload.agent.key },
                          body: { enabled: !payload.agent.enabled },
                        },
                        {
                          onSuccess: () => {
                            confirmationFocusRef.current = payload
                            confirmation.close()
                          },
                        },
                      )
                  }}
                />
              )
            }
          </AlertDialog>
          <Dialog handle={tagManagementDialog}>
            <TagManagementDialogContent type="agent" />
          </Dialog>
        </>
      )}
      {canManage && !accessDenied && <ConnectExternalAgent handle={connectDialog} />}
      {guide}
    </>
  )
}
