'use client'

import type { AvailableEvaluationWorkflowResponse as AvailableEvaluationWorkflow } from '@dify/contracts/api/console/workspaces/types.gen'
import { Button } from '@langgenius/dify-ui/button'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { useAtomValue } from 'jotai'
import { memo, useDeferredValue, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createWorkflowAppHref } from '@/app/components/apps/query-params'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { TextLink } from '@/app/components/base/text-link'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import Link from '@/next/link'
import { hasPermission } from '@/utils/permission'
import { useAvailableEvaluationWorkflows } from '../../queries'

type WorkflowSelectorProps = {
  value: string | null
  selectedWorkflowName?: string | null
  onSelect: (workflow: AvailableEvaluationWorkflow) => void
}

const PAGE_SIZE = 20

const getWorkflowName = (workflow: AvailableEvaluationWorkflow) => {
  return workflow.marked_name || workflow.app_name || workflow.id
}

function WorkflowIcon() {
  return (
    <span
      aria-hidden="true"
      className="flex size-5 shrink-0 items-center justify-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle"
    >
      <span className="i-ri-equalizer-2-line size-3.5 text-text-tertiary" />
    </span>
  )
}

const WorkflowSelector = ({ value, selectedWorkflowName, onSelect }: WorkflowSelectorProps) => {
  const { t } = useTranslation(['evaluation'])
  const { t: tCommon } = useTranslation(['common'])
  const [isOpen, setIsOpen] = useState(false)
  const [searchText, setSearchText] = useState('')
  const deferredSearchText = useDeferredValue(searchText)
  const listRef = useRef<HTMLDivElement>(null)
  const canCreateWorkflowApp = hasPermission(
    useAtomValue(workspacePermissionKeysAtom),
    'app.create_and_management',
  )

  const keyword = deferredSearchText.trim() || undefined

  const {
    data,
    fetchNextPage,
    hasNextPage,
    isError,
    isFetchNextPageError,
    isFetching,
    isFetchingNextPage,
    isLoading,
    isPlaceholderData,
    refetch,
  } = useAvailableEvaluationWorkflows(
    {
      page: 1,
      limit: PAGE_SIZE,
      keyword,
    },
    { enabled: isOpen },
  )

  const workflows = useMemo(() => {
    return (data?.pages ?? []).flatMap((page) => page.items)
  }, [data?.pages])

  const selectItems = useMemo(() => {
    const items = workflows.map((workflow) => ({
      value: workflow.app_id,
      label: getWorkflowName(workflow),
    }))

    if (value && !items.some((item) => item.value === value)) {
      items.push({
        value,
        label: selectedWorkflowName ?? '',
      })
    }

    return items
  }, [selectedWorkflowName, value, workflows])

  const handleSearchChange = (nextSearchText: string) => {
    setSearchText(nextSearchText)
    if (listRef.current) listRef.current.scrollTop = 0
  }

  const isInitialLoading = isLoading || (isFetching && workflows.length === 0)
  const workflowLabel = t(($) => $['metrics.custom.workflowLabel'])
  const searchLabel = tCommon(($) => $['operation.search'])

  return (
    <SelectFilterProvider filter={null} value={searchText} onValueChange={handleSearchChange}>
      <Select<string>
        open={isOpen}
        onOpenChange={setIsOpen}
        items={selectItems}
        value={value}
        onValueChange={(workflowId) => {
          if (!workflowId) return
          const workflow = workflows.find((item) => item.app_id === workflowId)
          if (workflow) onSelect(workflow)
        }}
      >
        <SelectTrigger aria-label={workflowLabel} className="gap-2 py-1 ps-1.5">
          <WorkflowIcon />
          <SelectValue<string> placeholder={t(($) => $['metrics.custom.workflowPlaceholder'])} />
          <SelectIcon />
        </SelectTrigger>

        <SelectPortal>
          <SelectPositioner>
            <SelectPopup className="w-(--anchor-width) min-w-[min(max(var(--anchor-width),17.5rem),var(--available-width))]">
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  spellCheck={false}
                  enterKeyHint="search"
                />
                <SelectClear />
              </SelectInputGroup>

              <SelectEmpty className="flex min-h-30 flex-col items-center justify-center gap-2 px-6 py-4 text-center">
                {isInitialLoading ? (
                  <>
                    <SpinnerIcon size="lg" />
                    <span className="sr-only">{tCommon(($) => $.loading)}</span>
                  </>
                ) : isError ? (
                  <>
                    <div>{tCommon(($) => $['dynamicSelect.error'])}</div>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => {
                        void refetch()
                      }}
                    >
                      {tCommon(($) => $['operation.retry'])}
                    </Button>
                  </>
                ) : keyword ? (
                  tCommon(($) => $.noData)
                ) : (
                  // Only published evaluation workflows can be picked; say so and where to make one.
                  <>
                    <div>{t(($) => $['metrics.custom.noEvaluationWorkflows'])}</div>
                    {canCreateWorkflowApp ? (
                      <TextLink
                        className="system-sm-medium"
                        render={<Link href={createWorkflowAppHref} />}
                      >
                        {t(($) => $['metrics.custom.createWorkflow'])}
                      </TextLink>
                    ) : null}
                  </>
                )}
              </SelectEmpty>

              <SelectList ref={listRef} aria-label={workflowLabel} className="max-h-60">
                {workflows.map((workflow) => (
                  <SelectItem<string> key={workflow.app_id} value={workflow.app_id}>
                    <SelectItemText className="flex items-center gap-2">
                      <WorkflowIcon />
                      <span className="min-w-0 truncate">{getWorkflowName(workflow)}</span>
                    </SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}

                {workflows.length > 0 && hasNextPage ? (
                  <InfiniteScrollSentinel
                    canLoadMore={!isFetching && !isPlaceholderData && !isFetchNextPageError}
                    onLoadMore={() => {
                      void fetchNextPage({ cancelRefetch: false })
                    }}
                    preloadDistance={100}
                    scrollContainerRef={listRef}
                  />
                ) : null}
              </SelectList>

              {isFetchingNextPage ? (
                <div role="status" aria-live="polite" className="flex justify-center px-3 py-2">
                  <SpinnerIcon size="sm" />
                  <span className="sr-only">{tCommon(($) => $.loading)}</span>
                </div>
              ) : null}
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

export default memo(WorkflowSelector)
