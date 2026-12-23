'use client'

import type { DatasetListResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { InfiniteData, UseInfiniteQueryResult } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import {
  AlertDialog,
  AlertDialogContent,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useMutation } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ResourceCardGrid, ResourceCardSkeleton } from '@/app/components/base/resource-card'
import { getAdjacentResourceCardEntries } from '@/app/components/base/resource-card/adjacent-entries'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'
import { consoleQuery } from '@/service/console'
import { DeleteDatasetConfirmation } from '../delete-dataset-confirmation'
import DatasetCard from './dataset-card'
import { useInvalidDatasetList } from './use-dataset-list'

const EMPTY_ON_OPEN_TAG_MANAGEMENT = () => {}

type DatasetListQuery = UseInfiniteQueryResult<InfiniteData<DatasetListResponse, number>>

type Props = {
  datasetList: DatasetListQuery['data'] | null
  fetchNextPage: DatasetListQuery['fetchNextPage']
  hasNextPage: DatasetListQuery['hasNextPage']
  isFetching: DatasetListQuery['isFetching']
  isFetchingNextPage: DatasetListQuery['isFetchingNextPage']
  isLoading: DatasetListQuery['isLoading']
  isPlaceholderData: DatasetListQuery['isPlaceholderData']
  emptyElement?: ReactNode
  onOpenTagManagement?: () => void
  stepByStepTourActionMenuHighlightPart?: string
  stepByStepTourActionMenuOpen?: boolean
  stepByStepTourCardTarget?: string
}

const Datasets = ({
  datasetList,
  fetchNextPage,
  hasNextPage,
  isFetching,
  isFetchingNextPage,
  isLoading,
  isPlaceholderData,
  emptyElement,
  onOpenTagManagement = EMPTY_ON_OPEN_TAG_MANAGEMENT,
  stepByStepTourActionMenuHighlightPart,
  stepByStepTourActionMenuOpen,
  stepByStepTourCardTarget,
}: Props) => {
  const { t } = useTranslation(['common', 'dataset'])
  const listRef = useRef<HTMLDivElement>(null)
  const [deleteDialog] = useState(() =>
    createAlertDialogHandle<{
      id: string
      adjacentFocusTargets: HTMLElement[]
      fallbackFocus: { current: HTMLElement | null }
    }>(),
  )
  const deletion = useMutation(
    consoleQuery.datasets.byDatasetId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const invalidDatasetList = useInvalidDatasetList()
  const anchorRef = useRef<HTMLDivElement>(null)
  const observerRef = useRef<IntersectionObserver>(null)
  const pages = datasetList?.pages ?? []
  const datasets = pages.flatMap(({ data }) => data)
  const showDatasetSkeleton =
    !isFetchingNextPage && (isLoading || (isPlaceholderData && isFetching && datasets.length === 0))

  useEffect(() => {
    if (anchorRef.current) {
      observerRef.current = new IntersectionObserver(
        (entries) => {
          if (entries[0]!.isIntersecting && hasNextPage && !isFetching && !isPlaceholderData)
            fetchNextPage()
        },
        {
          rootMargin: '100px',
        },
      )
      observerRef.current.observe(anchorRef.current)
    }
    return () => observerRef.current?.disconnect()
  }, [anchorRef, hasNextPage, isFetching, isPlaceholderData, fetchNextPage])

  const hasAnyDataset =
    (datasetList?.pages[0]?.total ?? 0) > 0 ||
    !!datasetList?.pages.some(({ data }) => data.length > 0)

  return (
    <div
      ref={listRef}
      tabIndex={-1}
      role="region"
      aria-label={t(($) => $.knowledge, { ns: 'dataset' })}
      aria-busy={isFetching}
      className="relative grow px-8 pt-2 pb-8 focus-visible:outline-2 focus-visible:outline-state-accent-solid"
    >
      {showDatasetSkeleton ? (
        <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })}>
          <div aria-hidden className={cn('gap-2.5', RESOURCE_CARD_GRID_CLASS_NAME)}>
            <ResourceCardSkeleton subtitle />
          </div>
        </div>
      ) : (
        datasets.length > 0 && (
          <ResourceCardGrid aria-label={t(($) => $.knowledge, { ns: 'dataset' })}>
            {datasets.map((dataset, index) => (
              <DatasetCard
                key={dataset.id}
                dataset={dataset}
                onDelete={(item) =>
                  deleteDialog.openWithPayload({
                    id: dataset.id,
                    adjacentFocusTargets: getAdjacentResourceCardEntries(item),
                    fallbackFocus: { current: null },
                  })
                }
                onSuccess={invalidDatasetList}
                onOpenTagManagement={onOpenTagManagement}
                stepByStepTourActionMenuHighlightPart={
                  index === 0 && stepByStepTourActionMenuOpen
                    ? stepByStepTourActionMenuHighlightPart
                    : undefined
                }
                stepByStepTourActionMenuOpen={
                  index === 0 ? stepByStepTourActionMenuOpen : undefined
                }
                stepByStepTourCardTarget={index === 0 ? stepByStepTourCardTarget : undefined}
              />
            ))}
          </ResourceCardGrid>
        )
      )}
      {!showDatasetSkeleton && !hasAnyDataset && emptyElement}
      {isFetchingNextPage && (
        <div className="flex w-full items-center justify-center">
          <Spinner aria-label={t(($) => $.loading, { ns: 'common' })} />
        </div>
      )}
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
              <DeleteDatasetConfirmation
                datasetId={payload.id}
                isPending={deletion.isPending}
                error={deletion.error}
                onConfirm={() => {
                  if (deletion.isPending) return
                  deletion.mutate(
                    { params: { dataset_id: payload.id } },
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
      <div ref={anchorRef} className="h-0" />
    </div>
  )
}

export default Datasets
