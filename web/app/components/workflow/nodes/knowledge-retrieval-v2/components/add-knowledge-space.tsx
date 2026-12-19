'use client'

import type { DialogProps } from '@langgenius/dify-ui/dialog'
import type { KnowledgeRetrievalV2SpaceSummary } from '../types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { canBindControlSpace, toControlSpaceSummary } from '../config-helpers'

const SPACE_PAGE_SIZE = 50
const MAX_CONTROL_SPACES = 10

type Props = Pick<DialogProps, 'modal'> & {
  onChange: (spaces: KnowledgeRetrievalV2SpaceSummary[]) => void
  selectedSpaces: KnowledgeRetrievalV2SpaceSummary[]
}

const AddKnowledgeSpace = ({ modal, onChange, selectedSpaces }: Props) => {
  const { t } = useTranslation(['common', 'workflow'])
  const [isOpen, setIsOpen] = useState(false)
  const selectedIds = useMemo(
    () => selectedSpaces.map((space) => space.control_space_id),
    [selectedSpaces],
  )
  const [draftIds, setDraftIds] = useState(selectedIds)
  const baseId = useId()
  const listRef = useRef<HTMLDivElement>(null)
  const spacesQuery = useInfiniteQuery({
    ...consoleQuery.knowledgeFs.spaces.get.infiniteOptions({
      input: (pageParam) => ({ query: { limit: SPACE_PAGE_SIZE, page: pageParam } }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
    }),
    enabled: isOpen,
  })
  const spaces = useMemo(
    () => spacesQuery.data?.pages.flatMap((page) => page.data) ?? [],
    [spacesQuery.data?.pages],
  )
  const summaryMap = useMemo(
    () =>
      new Map([
        ...selectedSpaces.map((space) => [space.control_space_id, space] as const),
        ...spaces.map((space) => {
          const summary = toControlSpaceSummary(space)
          return [summary.control_space_id, summary] as const
        }),
      ]),
    [selectedSpaces, spaces],
  )
  const selectedDraftSpaces = useMemo(
    () =>
      draftIds.map(
        (controlSpaceId) =>
          summaryMap.get(controlSpaceId) ?? {
            control_space_id: controlSpaceId,
            name: controlSpaceId,
          },
      ),
    [draftIds, summaryMap],
  )

  const close = useCallback(() => {
    setDraftIds(selectedIds)
    setIsOpen(false)
  }, [selectedIds])

  const toggleSpace = useCallback((controlSpaceId: string) => {
    setDraftIds((current) => {
      if (current.includes(controlSpaceId)) return current.filter((id) => id !== controlSpaceId)
      if (current.length >= MAX_CONTROL_SPACES) return current
      return [...current, controlSpaceId]
    })
  }, [])

  const confirm = useCallback(() => {
    onChange(selectedDraftSpaces)
    setIsOpen(false)
  }, [onChange, selectedDraftSpaces])

  return (
    <>
      <button
        type="button"
        aria-label={`${t(($) => $['operation.add'], { ns: 'common' })} ${t(($) => $['nodes.knowledgeRetrievalV2.knowledgeSpaces'], { ns: 'workflow' })}`}
        className="rounded-md border-none bg-transparent p-1 outline-hidden select-none hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={() => {
          setDraftIds(selectedIds)
          setIsOpen(true)
        }}
      >
        <span aria-hidden className="i-ri-add-line size-4 text-text-tertiary" />
      </button>
      <Dialog
        modal={modal}
        open={isOpen}
        onOpenChange={(open) => {
          if (!open) close()
        }}
      >
        <DialogContent backdropProps={{ forceRender: true }} className="w-100">
          <DialogHeader>
            <DialogTitle>
              {t(($) => $['nodes.knowledgeRetrievalV2.selectTitle'], { ns: 'workflow' })}
            </DialogTitle>
            <DialogHeaderCloseButton
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            />
          </DialogHeader>
          <form
            className="contents"
            onSubmit={(event) => {
              event.preventDefault()
              confirm()
            }}
          >
            <DialogBody>
              {spacesQuery.isLoading && spaces.length === 0 && (
                <div className="flex h-50">
                  <LoadingPlaceholder />
                </div>
              )}

              {spacesQuery.isError && spaces.length === 0 && (
                <div
                  role="alert"
                  className="flex flex-col items-center justify-center gap-2 rounded-lg border border-divider-subtle bg-components-panel-on-panel-item-bg p-4 text-center text-[13px] text-text-destructive"
                >
                  <p>
                    {t(($) => $['nodes.knowledgeRetrievalV2.loadSpacesError'], { ns: 'workflow' })}
                  </p>
                  <Button
                    size="sm"
                    loading={spacesQuery.isFetching}
                    onClick={() => void spacesQuery.refetch()}
                  >
                    {t(($) => $['operation.retry'], { ns: 'common' })}
                  </Button>
                </div>
              )}

              {spacesQuery.isSuccess && spaces.length === 0 && (
                <div className="flex h-32 items-center justify-center rounded-lg border border-divider-subtle bg-components-panel-on-panel-item-bg text-[13px] text-text-tertiary">
                  {t(($) => $['nodes.knowledgeRetrievalV2.noSpaces'], { ns: 'workflow' })}
                </div>
              )}

              {spaces.length > 0 && (
                <div ref={listRef} className="max-h-71.5 overflow-y-auto">
                  <Fieldset className="space-y-1">
                    <FieldsetLegend className="sr-only">
                      {t(($) => $['nodes.knowledgeRetrievalV2.selectTitle'], { ns: 'workflow' })}
                    </FieldsetLegend>
                    {spaces.map((space) => {
                      const summary = toControlSpaceSummary(space)
                      const selected = draftIds.includes(summary.control_space_id)
                      const unavailable = !canBindControlSpace(space)
                      // An existing ineligible selection stays enabled so it can be removed.
                      const disabled =
                        !selected && (unavailable || draftIds.length >= MAX_CONTROL_SPACES)
                      const rowId = `${baseId}-${summary.control_space_id}`
                      return (
                        <label
                          key={summary.control_space_id}
                          htmlFor={rowId}
                          className={cn(
                            'flex h-10 w-full items-center rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2 shadow-xs hover:border-components-panel-border hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-sm',
                            selected &&
                              'border-[1.5px] border-components-option-card-option-selected-border bg-state-accent-hover hover:border-components-option-card-option-selected-border hover:bg-state-accent-hover',
                            disabled ? 'cursor-not-allowed opacity-40' : 'cursor-pointer',
                          )}
                        >
                          <span aria-hidden className="me-2 shrink-0">
                            {summary.icon || '📗'}
                          </span>
                          <span
                            id={`${rowId}-name`}
                            className="w-0 grow truncate text-[13px] font-medium text-text-secondary"
                          >
                            {summary.name}
                          </span>
                          {unavailable && (
                            <Badge id={`${rowId}-status`} size="md" className="ms-1">
                              {t(($) => $['nodes.knowledgeRetrievalV2.unavailable'], {
                                ns: 'workflow',
                              })}
                            </Badge>
                          )}
                          <Checkbox
                            id={rowId}
                            className="ms-2 shrink-0"
                            aria-labelledby={`${rowId}-name`}
                            aria-describedby={unavailable ? `${rowId}-status` : undefined}
                            checked={selected}
                            disabled={disabled}
                            onCheckedChange={() => toggleSpace(summary.control_space_id)}
                          />
                        </label>
                      )
                    })}
                  </Fieldset>
                  {spacesQuery.isFetchingNextPage && (
                    <div className="flex w-full items-center justify-center">
                      <Spinner aria-label={t(($) => $.loading, { ns: 'common' })} />
                    </div>
                  )}
                  {spacesQuery.isFetchNextPageError && !spacesQuery.isFetchingNextPage && (
                    <div
                      role="alert"
                      className="mt-2 flex items-center justify-between gap-2 px-2 text-[13px] text-text-destructive"
                    >
                      <p>
                        {t(($) => $['nodes.knowledgeRetrievalV2.loadSpacesError'], {
                          ns: 'workflow',
                        })}
                      </p>
                      <Button size="sm" onClick={() => void spacesQuery.fetchNextPage()}>
                        {t(($) => $['operation.retry'], { ns: 'common' })}
                      </Button>
                    </div>
                  )}
                  {spacesQuery.hasNextPage && (
                    <InfiniteScrollSentinel
                      canLoadMore={!spacesQuery.isFetching && !spacesQuery.isFetchNextPageError}
                      onLoadMore={() => {
                        void spacesQuery.fetchNextPage({ cancelRefetch: false })
                      }}
                      preloadDistance={100}
                      scrollContainerRef={listRef}
                    />
                  )}
                </div>
              )}
            </DialogBody>

            {!spacesQuery.isLoading && (
              <DialogFooter>
                <div className="me-auto text-sm font-medium text-text-secondary">
                  {selectedDraftSpaces.length > 0 &&
                    t(($) => $['nodes.knowledgeRetrievalV2.selectedCount'], {
                      ns: 'workflow',
                      count: selectedDraftSpaces.length,
                    })}
                </div>
                <Button onClick={close}>{t(($) => $['operation.cancel'], { ns: 'common' })}</Button>
                <Button variant="primary" type="submit" disabled={spaces.length === 0}>
                  {t(($) => $['operation.add'], { ns: 'common' })}
                </Button>
              </DialogFooter>
            )}
          </form>
        </DialogContent>
      </Dialog>
    </>
  )
}

export default AddKnowledgeSpace
