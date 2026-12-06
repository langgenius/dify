'use client'

import type { AvailableEvaluationWorkflowResponse as AvailableEvaluationWorkflow } from '@dify/contracts/api/console/workspaces/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Combobox,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxStatus,
  ComboboxTrigger,
  createComboboxItems,
} from '@langgenius/dify-ui/combobox'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { useAtomValue } from 'jotai'
import * as React from 'react'
import { useDeferredValue, useId, useMemo, useRef, useState } from 'react'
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
    <span className="flex size-5 shrink-0 items-center justify-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-background-default-subtle">
      <span aria-hidden="true" className="i-ri-equalizer-2-line size-3.5 text-text-tertiary" />
    </span>
  )
}

const WorkflowSelector = ({ value, selectedWorkflowName, onSelect }: WorkflowSelectorProps) => {
  const { t } = useTranslation(['evaluation'])
  const { t: tCommon } = useTranslation(['common'])
  const labelId = useId()
  const valueId = useId()
  const listRef = useRef<HTMLDivElement>(null)
  const [isOpen, setIsOpen] = useState(false)
  const [searchText, setSearchText] = useState('')
  const deferredSearchText = useDeferredValue(searchText)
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
  const workflowItems = useMemo(
    () =>
      createComboboxItems(workflows, {
        getValue: (workflow) => workflow.app_id,
        getLabel: getWorkflowName,
      }),
    [workflows],
  )

  const currentWorkflowName = useMemo(() => {
    if (!value) return null

    const selectedWorkflow = workflows.find((workflow) => workflow.app_id === value)
    if (selectedWorkflow) return getWorkflowName(selectedWorkflow)

    return selectedWorkflowName ?? null
  }, [selectedWorkflowName, value, workflows])

  const isInitialLoading = isLoading || (isFetching && workflows.length === 0)

  return (
    <Combobox<string, false, AvailableEvaluationWorkflow>
      open={isOpen}
      onOpenChange={setIsOpen}
      items={workflowItems}
      filter={null}
      value={value}
      onValueChange={(workflowId) => {
        const workflow = workflows.find((item) => item.app_id === workflowId)
        if (workflow) onSelect(workflow)
      }}
      inputValue={searchText}
      onInputValueChange={setSearchText}
    >
      <ComboboxTrigger
        aria-labelledby={`${labelId} ${valueId}`}
        className="group flex w-full items-center gap-0.5 rounded-lg bg-components-input-bg-normal p-1 text-start"
      >
        <span id={labelId} className="sr-only">
          {t(($) => $['metrics.custom.workflowLabel'])}
        </span>
        <span className="flex min-w-0 grow items-center gap-2">
          <span className="flex size-6 shrink-0 items-center justify-center">
            <WorkflowIcon />
          </span>
          <span
            id={valueId}
            className={cn(
              'min-w-0 flex-1 truncate px-1 py-1 system-sm-regular',
              currentWorkflowName
                ? 'text-text-secondary'
                : 'text-components-input-text-placeholder',
            )}
          >
            {currentWorkflowName ??
              (value ? null : t(($) => $['metrics.custom.workflowPlaceholder']))}
          </span>
        </span>
        <span className="shrink-0 px-1 text-text-quaternary transition-colors group-hover:text-text-secondary">
          <span aria-hidden="true" className="i-ri-arrow-down-s-line size-4" />
        </span>
      </ComboboxTrigger>
      <ComboboxPortal>
        <ComboboxPositioner>
          <ComboboxPopup aria-label={t(($) => $['metrics.custom.workflowLabel'])}>
            <ComboboxInputGroup>
              <span
                aria-hidden="true"
                className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
              />
              <ComboboxInput
                aria-label={tCommon(($) => $['operation.search'])}
                placeholder={tCommon(($) => $['operation.search'])}
              />
            </ComboboxInputGroup>
            <ComboboxList ref={listRef}>
              <ComboboxCollection<AvailableEvaluationWorkflow>>
                {(workflow) => (
                  <ComboboxItem<string> key={workflow.app_id} value={workflow.app_id}>
                    <ComboboxItemText className="flex items-center gap-2">
                      <WorkflowIcon />
                      <span className="min-w-0 truncate">{getWorkflowName(workflow)}</span>
                    </ComboboxItemText>
                    <ComboboxItemIndicator />
                  </ComboboxItem>
                )}
              </ComboboxCollection>
              {hasNextPage && (
                <InfiniteScrollSentinel
                  canLoadMore={!isFetching && !isFetchNextPageError}
                  onLoadMore={() => {
                    void fetchNextPage({ cancelRefetch: false })
                  }}
                  preloadDistance={100}
                  scrollContainerRef={listRef}
                />
              )}
            </ComboboxList>
            <ComboboxStatus>
              {isInitialLoading || isFetchingNextPage ? (
                <span
                  className={cn('flex items-center justify-center', isInitialLoading && 'h-26')}
                >
                  <SpinnerIcon size={isInitialLoading ? 'large' : 'small'} />
                  <span className="sr-only">{tCommon(($) => $.loading)}</span>
                </span>
              ) : null}
            </ComboboxStatus>
            <ComboboxEmpty>
              {isInitialLoading ? null : keyword ? (
                <span className="flex h-26 items-center justify-center">
                  {tCommon(($) => $.noData)}
                </span>
              ) : (
                <span className="flex min-h-26 flex-col items-center justify-center gap-2 px-3 py-2 text-center">
                  {t(($) => $['metrics.custom.noEvaluationWorkflows'])}
                  {canCreateWorkflowApp && (
                    <TextLink
                      className="system-sm-medium"
                      render={<Link href={createWorkflowAppHref} />}
                    >
                      {t(($) => $['metrics.custom.createWorkflow'])}
                    </TextLink>
                  )}
                </span>
              )}
            </ComboboxEmpty>
          </ComboboxPopup>
        </ComboboxPositioner>
      </ComboboxPortal>
    </Combobox>
  )
}

export default React.memo(WorkflowSelector)
