import type {
  CallTargetListItem,
  CallTargetListResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import type { Ref } from 'react'
import type { AgentSelectorSource } from '@/app/components/workflow/block-selector/agent-selector-content'
import { Button } from '@langgenius/dify-ui/button'
import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { startTransition, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  CallAgentAvatar,
  ExternalCallAgentBadge,
} from '@/app/components/base/chat/call-agent-identity'
import { SearchInput } from '@/app/components/base/search-input'
import { AgentSelectorContent } from '@/app/components/workflow/block-selector/agent-selector-content'
import { WorkflowAgentSelectorSkeleton } from '@/app/components/workflow/block-selector/workflow-agent-selector-skeleton'
import { consoleQuery } from '@/service/console'
import { keepPreviousDataForKey } from '@/service/query-placeholder'
import { useWorkflowConfig } from '../config-context'
import { useCallAgentPresentation } from './use-agent-presentation'

const PAGE_SIZE = 10
type PickerVariant = 'configure' | 'mention'

function CallAgentOption({
  variant,
  agent,
  added,
  disabled,
  loading,
  onSelect,
}: {
  variant: PickerVariant
  agent: CallTargetListItem
  added: boolean
  disabled: boolean
  loading: boolean
  onSelect: (agent: CallTargetListItem) => void
}) {
  const { t } = useTranslation(['common'])
  const { name, target } = agent
  const { role, icon } = useCallAgentPresentation(target, name)

  return (
    <Button
      variant="ghost"
      disabled={added || disabled}
      loading={loading}
      className="min-h-12 w-full shrink-0 justify-start gap-2 rounded-lg py-1.5 ps-2 pe-3"
      onClick={() => onSelect(agent)}
    >
      <span className="inline-flex shrink-0 text-text-primary">
        <CallAgentAvatar kind={target.kind} icon={icon} />
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5 text-start">
        <span className="truncate system-sm-medium text-text-secondary" title={name}>
          {name}
        </span>
        {(variant === 'mention' || target.kind === 'external' || role?.trim()) && (
          <span className="flex min-h-4.5 min-w-0 items-center gap-1">
            {target.kind === 'external' && <ExternalCallAgentBadge />}
            {role && (
              <span className="truncate system-xs-regular text-text-tertiary" title={role}>
                {role}
              </span>
            )}
          </span>
        )}
      </span>
      {added && (
        <span className="shrink-0 system-xs-regular text-text-quaternary">
          {t(($) => $['operation.added'])}
        </span>
      )}
    </Button>
  )
}

export function CallAgentPicker({
  variant = 'mention',
  agentId,
  addedAgentIds,
  pendingTargetId,
  pending,
  error,
  initialSearch = '',
  searchInputRef,
  onSelect,
  onConnectExternal,
}: {
  variant?: PickerVariant
  agentId: string
  addedAgentIds: ReadonlySet<string>
  pendingTargetId?: string
  pending: boolean
  error?: string
  initialSearch?: string
  searchInputRef?: Ref<HTMLInputElement>
  onSelect: (agent: CallTargetListItem) => void
  onConnectExternal?: () => void
}) {
  const { t } = useTranslation(['agentRoster', 'common'])
  const [source, setSource] = useState<AgentSelectorSource>('all')
  const [search, setSearch] = useState(initialSearch)
  const keyword = useDebouncedValue(search.trim(), 300)
  const isSearching = search.trim() !== keyword
  const workflow = useWorkflowConfig()
  const workflowTargets =
    consoleQuery.apps.byAppId.workflows.draft.nodes.byNodeId.agentComposer.callAgents.get
  const agentTargets = consoleQuery.agent.byAgentId.composer.callAgents.get
  const getQuery = (page: number) => ({
    page,
    limit: PAGE_SIZE,
    ...(source === 'all' ? {} : { kind: source }),
    ...(keyword ? { keyword } : {}),
  })
  const pagination = {
    initialPageParam: 1,
    // Only the connection permission carries across filters. Show a skeleton instead of old rows.
    placeholderData:
      variant === 'configure'
        ? keepPreviousDataForKey(
            workflow
              ? workflowTargets.key({
                  type: 'infinite',
                  input: { params: { app_id: workflow.appId, node_id: workflow.nodeId } },
                })
              : agentTargets.key({ type: 'infinite', input: { params: { agent_id: agentId } } }),
          )
        : undefined,
    getNextPageParam: (
      page: CallTargetListResponse,
      _pages: CallTargetListResponse[],
      pageNumber: number,
    ) => (page.has_more ? pageNumber + 1 : undefined),
    meta: { errorToast: false as const },
  }
  const available = useInfiniteQuery(
    workflow
      ? workflowTargets.infiniteOptions({
          ...pagination,
          input: (page: number) => ({
            params: { app_id: workflow.appId, node_id: workflow.nodeId },
            query: getQuery(page),
          }),
        })
      : agentTargets.infiniteOptions({
          ...pagination,
          input: (page: number) => ({ params: { agent_id: agentId }, query: getQuery(page) }),
        }),
  )
  const hasResults = available.data !== undefined && !available.isPlaceholderData
  const items = available.data?.pages.flatMap((page) => page.items) ?? []
  const capabilities = useQuery(consoleQuery.externalAgents.capabilities.get.queryOptions())
  const showConnect =
    (variant === 'mention' || source !== 'dify') &&
    capabilities.data?.enabled &&
    available.data?.pages[0]?.can_connect_external
  const emptySearch =
    variant === 'configure'
      ? t(($) => $['roster.nodeSelector.emptySearch'])
      : t(($) => $['roster.emptySearch'])

  return (
    <AgentSelectorContent
      source={source}
      onSourceChange={
        variant === 'configure' ? (next) => startTransition(() => setSource(next)) : setSource
      }
      showSourceTabs
      listClassName="max-h-62 min-h-0"
      search={
        <SearchInput
          ref={searchInputRef}
          value={search}
          onValueChange={setSearch}
          aria-label={t(($) => $['roster.searchLabel'])}
          placeholder={t(($) => $['roster.nodeSelector.searchPlaceholder'])}
        />
      }
      afterList={
        error && (
          <p role="alert" className="px-4 py-2 system-xs-regular text-text-destructive">
            {error}
          </p>
        )
      }
      action={
        showConnect &&
        onConnectExternal && (
          <div className="border-t border-divider-subtle p-1">
            <Button
              variant="ghost"
              size="sm"
              disabled={pending || available.isPlaceholderData}
              className="h-8 w-full justify-start gap-2 rounded-lg ps-3 pe-2 system-xs-medium text-text-secondary"
              onClick={onConnectExternal}
            >
              <span aria-hidden className="i-ri-add-line size-3.5 shrink-0 text-text-tertiary" />
              {t(($) => $['external.connect'])}
            </Button>
          </div>
        )
      }
    >
      {!hasResults && !available.isFetchedAfterMount ? (
        <WorkflowAgentSelectorSkeleton />
      ) : !hasResults ? (
        <div className="flex items-center justify-between gap-2 px-3 py-2">
          <p role="status" className="system-xs-regular text-text-tertiary">
            {t(($) => $['roster.loadingError'])}
          </p>
          <Button
            variant="ghost"
            size="sm"
            loading={available.isFetching}
            onClick={() => void available.refetch()}
          >
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        </div>
      ) : (
        <>
          {items.map((agent) => (
            <CallAgentOption
              key={`${agent.target.kind}:${agent.target.id}`}
              variant={variant}
              agent={agent}
              added={addedAgentIds.has(agent.target.id)}
              disabled={isSearching || (pending && pendingTargetId !== agent.target.id)}
              loading={pendingTargetId === agent.target.id}
              onSelect={onSelect}
            />
          ))}
          {!isSearching && items.length === 0 && (
            <p role="status" className="px-3 py-2 system-sm-regular text-text-tertiary">
              {keyword ? emptySearch : t(($) => $['roster.empty'])}
            </p>
          )}
          {available.hasNextPage && !isSearching && (
            <Button
              variant="ghost"
              loading={available.isFetchingNextPage}
              disabled={available.isFetching && !available.isFetchingNextPage}
              onClick={() => void available.fetchNextPage()}
            >
              {t(($) => $['roster.loadMore'])}
            </Button>
          )}
        </>
      )}
    </AgentSelectorContent>
  )
}
