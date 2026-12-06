'use client'

import type { AvailableEvaluationWorkflowResponse as AvailableEvaluationWorkflow } from '@dify/contracts/api/console/workspaces/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useAtomValue } from 'jotai'
import * as React from 'react'
import { useDeferredValue, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { createWorkflowAppHref } from '@/app/components/apps/query-params'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { SearchInput } from '@/app/components/base/search-input'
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

const isSelectedWorkflow = (workflow: AvailableEvaluationWorkflow, value: string | null) =>
  workflow.app_id === value

const WorkflowSelector = ({ value, selectedWorkflowName, onSelect }: WorkflowSelectorProps) => {
  const { t } = useTranslation(['evaluation'])
  const { t: tCommon } = useTranslation(['common'])
  const [isOpen, setIsOpen] = useState(false)
  const [searchText, setSearchText] = useState('')
  const deferredSearchText = useDeferredValue(searchText)
  const viewportRef = useRef<HTMLDivElement>(null)
  const canCreateWorkflowApp = hasPermission(
    useAtomValue(workspacePermissionKeysAtom),
    'app.create_and_management',
  )

  const keyword = deferredSearchText.trim() || undefined

  const {
    data,
    fetchNextPage,
    hasNextPage,
    isFetchNextPageError,
    isFetching,
    isFetchingNextPage,
    isLoading,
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

  const currentWorkflowName = useMemo(() => {
    if (!value) return null

    const selectedWorkflow = workflows.find((workflow) => isSelectedWorkflow(workflow, value))
    if (selectedWorkflow) return getWorkflowName(selectedWorkflow)

    return selectedWorkflowName ?? null
  }, [selectedWorkflowName, value, workflows])

  const handleOpenChange = (nextOpen: boolean) => {
    setIsOpen(nextOpen)

    if (!nextOpen) setSearchText('')
  }

  return (
    <Popover open={isOpen} onOpenChange={handleOpenChange}>
      <PopoverTrigger
        render={
          <button
            type="button"
            className="group flex w-full items-center gap-0.5 rounded-lg bg-components-input-bg-normal p-1 text-start hover:bg-components-input-bg-normal focus-visible:bg-components-input-bg-normal"
            aria-label={t(($) => $['metrics.custom.workflowLabel'])}
          >
            <div className="flex min-w-0 grow items-center gap-2">
              <div className="flex h-6 w-6 shrink-0 items-center justify-center">
                <div className="flex h-5 w-5 items-center justify-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle">
                  <span
                    aria-hidden="true"
                    className="i-ri-equalizer-2-line h-3.5 w-3.5 text-text-tertiary"
                  />
                </div>
              </div>
              <div className="min-w-0 flex-1 px-1 py-1 text-start">
                <div
                  className={cn(
                    'truncate system-sm-regular',
                    currentWorkflowName
                      ? 'text-text-secondary'
                      : 'text-components-input-text-placeholder',
                  )}
                >
                  {currentWorkflowName ??
                    (value ? null : t(($) => $['metrics.custom.workflowPlaceholder']))}
                </div>
              </div>
            </div>
            <span className="shrink-0 px-1 text-text-quaternary transition-colors group-hover:text-text-secondary">
              <span aria-hidden="true" className="i-ri-arrow-down-s-line h-4 w-4" />
            </span>
          </button>
        }
      />

      <PopoverContent
        side="bottom"
        align="start"
        sideOffset={4}
        className="w-(--anchor-width) min-w-[280px] overflow-hidden p-0"
      >
        <div className="bg-components-panel-bg">
          <div className="p-2 pb-1">
            <SearchInput value={searchText} onValueChange={setSearchText} />
          </div>

          {isLoading || (isFetching && workflows.length === 0) ? (
            <div className="flex h-[120px] items-center justify-center">
              <Spinner size="large" aria-label={tCommon(($) => $.loading)} />
            </div>
          ) : !workflows.length && keyword ? (
            <div className="flex h-[120px] items-center justify-center system-sm-regular text-text-tertiary">
              {tCommon(($) => $.noData)}
            </div>
          ) : !workflows.length ? (
            // Only published evaluation workflows can be picked; say so and where to make one.
            <div className="flex min-h-[120px] flex-col items-center justify-center gap-2 px-6 py-4 text-center">
              <div className="system-sm-regular text-text-tertiary">
                {t(($) => $['metrics.custom.noEvaluationWorkflows'])}
              </div>
              {canCreateWorkflowApp && (
                <TextLink
                  className="system-sm-medium"
                  render={<Link href={createWorkflowAppHref} />}
                >
                  {t(($) => $['metrics.custom.createWorkflow'])}
                </TextLink>
              )}
            </div>
          ) : (
            <ScrollArea key={keyword} className="max-h-[240px] overflow-hidden">
              <ScrollAreaViewport ref={viewportRef} className="max-h-[240px]">
                <ScrollAreaContent
                  className="p-1"
                  role="listbox"
                  aria-label={t(($) => $['metrics.custom.workflowLabel'])}
                >
                  {workflows.map((workflow) => (
                    <button
                      key={workflow.id}
                      type="button"
                      role="option"
                      aria-selected={isSelectedWorkflow(workflow, value)}
                      className="flex w-full items-center gap-2 rounded-lg px-2 py-1 text-start hover:bg-state-base-hover"
                      onClick={() => {
                        onSelect(workflow)
                        setIsOpen(false)
                        setSearchText('')
                      }}
                    >
                      <div className="flex h-6 w-6 shrink-0 items-center justify-center">
                        <div className="flex h-5 w-5 items-center justify-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle">
                          <span
                            aria-hidden="true"
                            className="i-ri-equalizer-2-line h-3.5 w-3.5 text-text-tertiary"
                          />
                        </div>
                      </div>
                      <div className="min-w-0 flex-1 truncate px-1 py-1 system-sm-medium text-text-secondary">
                        {getWorkflowName(workflow)}
                      </div>
                      {isSelectedWorkflow(workflow, value) && (
                        <span
                          aria-hidden="true"
                          className="i-ri-check-line h-4 w-4 shrink-0 text-text-accent"
                        />
                      )}
                    </button>
                  ))}

                  {isFetchingNextPage && (
                    <div className="flex justify-center px-3 py-2">
                      <Spinner size="small" aria-label={tCommon(($) => $.loading)} />
                    </div>
                  )}
                  {hasNextPage && (
                    <InfiniteScrollSentinel
                      canLoadMore={!isFetching && !isFetchNextPageError}
                      onLoadMore={() => {
                        void fetchNextPage({ cancelRefetch: false })
                      }}
                      preloadDistance={100}
                      scrollContainerRef={viewportRef}
                    />
                  )}
                </ScrollAreaContent>
              </ScrollAreaViewport>
              <ScrollAreaScrollbar orientation="vertical">
                <ScrollAreaThumb />
              </ScrollAreaScrollbar>
            </ScrollArea>
          )}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default React.memo(WorkflowSelector)
