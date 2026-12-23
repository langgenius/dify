import type { AgentInviteOptionResponse } from '@dify/contracts/api/console/agent/types.gen'
import type { AgentRosterNodeData } from './types'
import type { ExternalAgentWorkflowPreviewAgent } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue } from 'jotai'
import { useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { SearchInputClear } from '@/app/components/base/search-input'
import { useSearchInput } from '@/app/components/base/search-input/use-search-input'
import { useNodePlanLimitMessage } from '@/app/components/billing/plan-limit/use-node-plan-limit-message'
import { editorAppIdAtom } from '@/app/components/workflow/editor-resource/state'
import { ExternalAgentOptions } from '@/features/agent-v2/external-agent/workflow-preview/agent-options'
import { CompactTagFilter } from '@/features/tag-management/tag-filter'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { AGENT_SELECTOR_PAGE_SIZE, toAgentRosterNodeData } from './agent-selector-data'
import { WorkflowAgentSelectorSkeleton } from './workflow-agent-selector-skeleton'

type AgentSource = 'all' | 'dify' | 'external'

type WorkflowAgentSelectorContentProps = {
  onSelect: (agent: AgentRosterNodeData) => void
  onSelectExternal?: (
    agent: ExternalAgentWorkflowPreviewAgent,
    includeMatching?: boolean,
  ) => void | Promise<boolean>
  matchingExternalNodes?: { count: number; previousAgentName?: string }
  onStartFromScratch?: () => void
  onRequestClose: () => void
}

export function WorkflowAgentSelectorContent({
  onSelect,
  onSelectExternal,
  matchingExternalNodes,
  onStartFromScratch,
  onRequestClose,
}: WorkflowAgentSelectorContentProps) {
  const { t } = useTranslation(['agentRoster', 'workflow', 'common', 'navigation'])
  const planLimitMessage = useNodePlanLimitMessage()
  const externalBetaId = useId()
  const appId = useAtomValue(editorAppIdAtom)
  const [selectedSource, setSelectedSource] = useState<AgentSource>('all')
  const [includeMatching, setIncludeMatching] = useState(true)
  const [search, setSearch] = useState('')
  const [hasSearched, setHasSearched] = useState(false)
  const { inputProps, canClear, clearProps } = useSearchInput({
    value: search,
    onValueChange: (value) => {
      setHasSearched(true)
      setSearch(value)
    },
  })
  const keyword = useDebouncedValue(search.trim(), 300)
  const [selectedTagIds, setSelectedTagIds] = useState<string[]>([])
  const tagCatalog = useQuery(
    consoleQuery.tags.get.queryOptions({
      input: { query: { type: 'agent' } },
      enabled: selectedTagIds.length > 0,
    }),
  )
  let tagIds = selectedTagIds
  if (selectedTagIds.length > 0 && tagCatalog.isSuccess && !tagCatalog.isFetching) {
    const available = new Set(tagCatalog.data.map((tag) => tag.id))
    const validTagIds = selectedTagIds.filter((id) => available.has(id))
    if (validTagIds.length !== selectedTagIds.length) {
      tagIds = validTagIds
      setSelectedTagIds(validTagIds)
    }
  }
  const tagPortalRef = useRef<HTMLDivElement>(null)
  const capabilities = useQuery(
    consoleQuery.externalAgents.capabilities.get.queryOptions({
      enabled: Boolean(onSelectExternal),
    }),
  )
  const canShowExternal = Boolean(onSelectExternal && capabilities.data?.enabled)
  const isExternalAvailabilityPending = Boolean(onSelectExternal) && capabilities.isPending
  const source = selectedSource === 'external' && !canShowExternal ? 'all' : selectedSource
  const showExternal = canShowExternal && source !== 'dify'
  const agentsQuery = useInfiniteQuery(
    consoleQuery.agent.inviteOptions.get.infiniteOptions({
      input: (page: number) => ({
        query: {
          limit: AGENT_SELECTOR_PAGE_SIZE,
          page,
          ...(appId ? { app_id: appId } : {}),
          ...(keyword ? { keyword } : {}),
          ...(tagIds.length ? { tag_ids: tagIds } : {}),
        },
      }),
      initialPageParam: 1,
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      enabled: source !== 'external',
      gcTime: 0,
      staleTime: 0,
      placeholderData: keepPreviousData,
    }),
  )
  const difyAgents =
    source === 'external' ? [] : (agentsQuery.data?.pages.flatMap((page) => page.data) ?? [])
  const isLoading = !hasSearched && source !== 'external' && agentsQuery.isPending
  const hasDifyError = source !== 'external' && agentsQuery.isError
  const isKeywordCurrent = search.trim() === keyword
  const isDifyEmpty =
    agentsQuery.isSuccess && !agentsQuery.isPlaceholderData && difyAgents.length === 0
  const showDifyEmpty =
    isKeywordCurrent && isDifyEmpty && !showExternal && !isExternalAvailabilityPending
  const sources: AgentSource[] = ['all', 'dify', 'external']

  const selectDifyAgent = (agent: AgentInviteOptionResponse) => {
    if (!agent.active_config_snapshot_id || agent.status === 'disabled') return
    onRequestClose()
    onSelect(toAgentRosterNodeData(agent))
  }

  const agentList = (
    <>
      {isLoading && <WorkflowAgentSelectorSkeleton />}
      {hasDifyError && (
        <p role="status" className="px-3 py-2 system-sm-regular text-text-tertiary">
          {t(($) => $['roster.loadingError'])}
        </p>
      )}
      {!hasDifyError &&
        difyAgents.map((agent) => {
          const isPlanDisabled = agent.status === 'disabled'
          const row = (
            <Button
              key={agent.id}
              variant="ghost"
              aria-description={isPlanDisabled ? planLimitMessage : undefined}
              disabled={isPlanDisabled || !agent.active_config_snapshot_id}
              focusableWhenDisabled
              className="h-auto min-h-8 w-full shrink-0 justify-start gap-2 rounded-lg py-1.5 ps-3 pe-2"
              onClick={() => selectDifyAgent(agent)}
            >
              <AppIcon
                size="small"
                className={cn(isPlanDisabled && 'opacity-50')}
                icon={{ ...agent, icon_url: agent.icon }}
              />
              <span
                className={cn(
                  'flex min-w-0 flex-1 flex-col text-start',
                  isPlanDisabled && 'opacity-50',
                )}
              >
                <span className="flex min-w-0 items-center gap-2">
                  <span className="truncate system-sm-medium text-text-secondary">
                    {agent.name}
                  </span>
                  {canShowExternal && source === 'all' && (
                    <span className="shrink-0 system-xs-regular text-text-quaternary">
                      {t(($) => $['roster.nodeSelector.source.dify'])}
                    </span>
                  )}
                </span>
                {(agent.role || agent.description) && (
                  <span className="truncate system-xs-regular text-text-tertiary">
                    {agent.role || agent.description}
                  </span>
                )}
                {!agent.active_config_snapshot_id && (
                  <span className="system-xs-regular text-text-tertiary">
                    {t(($) => $['nodes.agent.modelNotSelected'], { ns: 'workflow' })}
                  </span>
                )}
              </span>
            </Button>
          )
          if (!isPlanDisabled) return row
          return (
            <Tooltip key={agent.id}>
              <TooltipTrigger render={row} />
              <TooltipContent role="tooltip">{planLimitMessage}</TooltipContent>
            </Tooltip>
          )
        })}
      {source !== 'external' && agentsQuery.hasNextPage && (
        <Button
          variant="ghost"
          disabled={agentsQuery.isFetching}
          onClick={() => void agentsQuery.fetchNextPage()}
        >
          {agentsQuery.isFetchingNextPage
            ? t(($) => $.loading, { ns: 'common' })
            : t(($) => $['roster.loadMore'])}
        </Button>
      )}
      {source === 'all' && isExternalAvailabilityPending && !hasSearched && (
        <WorkflowAgentSelectorSkeleton />
      )}
      {showExternal && onSelectExternal && (
        <ExternalAgentOptions
          keyword={keyword}
          showInitialLoading={!hasSearched}
          tagIds={tagIds}
          showEmpty={isKeywordCurrent && (source === 'external' || isDifyEmpty)}
          showError={source === 'external'}
          onSelect={async (agent) => {
            const selected = await (matchingExternalNodes
              ? onSelectExternal(agent, includeMatching)
              : onSelectExternal(agent))
            if (selected !== false) onRequestClose()
          }}
        />
      )}
      {showDifyEmpty && (
        <p role="status" className="px-3 py-2 system-sm-regular text-text-tertiary">
          {keyword || tagIds.length
            ? t(($) => $['roster.emptySearch'])
            : t(($) => $['roster.empty'])}
        </p>
      )}
    </>
  )

  return (
    <>
      <div className="p-2">
        <InputGroup>
          <InputGroupInput
            {...inputProps}
            name="query"
            autoComplete="off"
            enterKeyHint="search"
            aria-label={t(($) => $['roster.searchLabel'])}
            placeholder={t(($) => $['roster.nodeSelector.searchPlaceholder'])}
          />
          <InputGroupAddon>
            <span
              aria-hidden
              className="i-ri-search-line size-4 text-components-input-text-placeholder"
            />
          </InputGroupAddon>
          <InputGroupAddon align="inline-end" className="gap-1">
            {canClear && (
              <SearchInputClear
                {...clearProps}
                aria-label={t(($) => $['operation.clear'], { ns: 'common' })}
              />
            )}
            <Separator decorative orientation="vertical" className="h-3.5" />
            <CompactTagFilter
              type="agent"
              value={tagIds}
              onChange={setSelectedTagIds}
              container={tagPortalRef}
            />
          </InputGroupAddon>
        </InputGroup>
      </div>
      {canShowExternal ? (
        <Tabs
          value={source}
          onValueChange={(value) => {
            if (value === 'all' || value === 'dify' || value === 'external')
              setSelectedSource(value)
          }}
        >
          <TabsList
            aria-label={t(($) => $['roster.nodeSelector.dialogLabel'])}
            className="h-8 gap-0.5 border-b border-divider-subtle px-3"
          >
            {sources.map((tab) => (
              <TabsTab
                key={tab}
                value={tab}
                aria-describedby={tab === 'external' ? externalBetaId : undefined}
                className="h-6 gap-1 rounded-md border-0 px-2 py-1 system-xs-medium text-text-tertiary data-active:bg-state-base-hover-alt data-active:text-text-primary"
              >
                {t(($) => $[`roster.nodeSelector.tabs.${tab}`])}
                {tab === 'external' && (
                  <Badge id={externalBetaId} aria-hidden size="xs">
                    {t(($) => $['menus.status'], { ns: 'navigation' })}
                  </Badge>
                )}
              </TabsTab>
            ))}
          </TabsList>
          {sources.map((tab) => (
            <TabsPanel
              key={tab}
              value={tab}
              className="flex max-h-64 min-h-26 flex-col overflow-y-auto overscroll-contain p-1"
            >
              {agentList}
            </TabsPanel>
          ))}
        </Tabs>
      ) : (
        <div className="flex max-h-64 min-h-26 flex-col overflow-y-auto overscroll-contain p-1">
          {agentList}
        </div>
      )}
      {showExternal && matchingExternalNodes && (
        <Field className="gap-0.5 py-2 ps-3 pe-2">
          <FieldLabel className="flex w-full cursor-pointer items-start gap-2 py-0 system-sm-medium text-text-primary">
            <Checkbox checked={includeMatching} onCheckedChange={setIncludeMatching} />
            <span className="min-w-0 wrap-break-word">
              {t(($) => $['roster.nodeSelector.alsoConnectOtherNodes'], {
                count: matchingExternalNodes.count,
              })}
            </span>
          </FieldLabel>
          {matchingExternalNodes.previousAgentName && (
            <FieldDescription className="py-0 ps-6 system-xs-medium wrap-break-word">
              {t(($) => $['roster.nodeSelector.previouslyUsedAgent'], {
                name: matchingExternalNodes.previousAgentName,
              })}
            </FieldDescription>
          )}
        </Field>
      )}
      {onStartFromScratch && source !== 'external' && (
        <div className="border-t border-divider-subtle p-1">
          <Button
            variant="ghost"
            className="h-8 w-full justify-start gap-2 rounded-lg ps-3 pe-2 system-xs-medium text-text-secondary"
            onClick={() => {
              onRequestClose()
              onStartFromScratch()
            }}
          >
            <span aria-hidden className="i-ri-add-line size-4 shrink-0 text-text-tertiary" />
            {t(($) => $['roster.nodeSelector.startFromScratch'])}
          </Button>
        </div>
      )}
      <div className="flex h-8 items-center border-t border-divider-subtle px-4">
        <Link
          href={source === 'external' ? '/agents?agent_type=external' : '/agents'}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-0.5 rounded-sm system-xs-medium text-text-tertiary hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
        >
          {t(($) => $['roster.nodeSelector.manageInAgentConsole'])}
          <span aria-hidden className="i-ri-arrow-right-up-line size-3" />
        </Link>
      </div>
      <div ref={tagPortalRef} />
    </>
  )
}
