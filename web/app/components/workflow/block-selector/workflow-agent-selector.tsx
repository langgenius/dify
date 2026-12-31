import type { AgentRosterNodeData } from './types'
import type { ExternalAgentWorkflowPreviewAgent } from '@/features/agent-v2/external-agent/workflow-preview/types'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInputClear } from '@/app/components/base/search-input'
import { useSearchInput } from '@/app/components/base/search-input/use-search-input'
import { ExternalAgentOptions } from '@/features/agent-v2/external-agent/workflow-preview/agent-options'
import { CompactTagFilter } from '@/features/tag-management/tag-filter'
import { consoleQuery } from '@/service/console'
import { AgentSelectorContent } from './agent-selector-content'
import { WorkflowAgentSelectorSkeleton } from './workflow-agent-selector-skeleton'

type WorkflowAgentSelectorContentProps = {
  onSelect?: (agent: AgentRosterNodeData) => void
  onSelectExternal?: (
    agent: ExternalAgentWorkflowPreviewAgent,
    includeMatching?: boolean,
  ) => void | Promise<boolean>
  matchingExternalNodes?: { count: number; previousAgentName?: string }
  onStartFromScratch?: () => void
  onRequestClose: () => void
}

export function WorkflowAgentSelectorContent({
  onSelectExternal,
  matchingExternalNodes,
  onRequestClose,
}: WorkflowAgentSelectorContentProps) {
  const { t } = useTranslation(['agentRoster', 'workflow', 'common', 'navigation'])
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
  const isKeywordCurrent = search.trim() === keyword

  const agentList = (
    <>
      {isExternalAvailabilityPending && !hasSearched && <WorkflowAgentSelectorSkeleton />}
      {canShowExternal && onSelectExternal && (
        <ExternalAgentOptions
          keyword={keyword}
          showInitialLoading={!hasSearched}
          tagIds={tagIds}
          showEmpty={isKeywordCurrent}
          showError
          onSelect={async (agent) => {
            const selected = await (matchingExternalNodes
              ? onSelectExternal(agent, includeMatching)
              : onSelectExternal(agent))
            if (selected !== false) onRequestClose()
          }}
        />
      )}
      {!isExternalAvailabilityPending && !canShowExternal && (
        <p role="status" className="px-3 py-2 system-sm-regular text-text-tertiary">
          {t(($) => $['roster.empty'])}
        </p>
      )}
    </>
  )

  return (
    <>
      <AgentSelectorContent
        source="external"
        onSourceChange={() => {}}
        showSourceTabs={false}
        activeTabClassName=""
        externalTabBadge={t(($) => $['menus.status'], { ns: 'navigation' })}
        search={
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
        }
        afterList={
          canShowExternal &&
          matchingExternalNodes && (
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
          )
        }
      >
        {agentList}
      </AgentSelectorContent>
      <div ref={tagPortalRef} />
    </>
  )
}
