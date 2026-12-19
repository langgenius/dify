'use client'
import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { DialogProps } from '@langgenius/dify-ui/dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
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
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { TextLink } from '@/app/components/base/text-link'
import { ModelFeatureEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import FeatureIcon from '@/app/components/header/account-setting/model-provider-page/model-selector/feature-icon'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { useKnowledge } from '@/hooks/use-knowledge'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'

type ISelectDataSetProps = Pick<DialogProps, 'modal'> & {
  isShow: boolean
  onClose: () => void
  selectedIds: string[]
  onSelect: (dataSet: DatasetDetailWithPartialMembersResponse[]) => void
}

const SelectDataSet = ({ isShow, modal, onClose, selectedIds, onSelect }: ISelectDataSetProps) => {
  const { t } = useTranslation(['appDebug', 'common', 'dataset'])
  const [selectedIdsInModal, setSelectedIdsInModal] = useState(() => selectedIds)
  const canSelectMulti = true
  const { formatIndexingTechniqueAndMethod } = useKnowledge()
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canCreateDataset = hasPermission(workspacePermissionKeys, 'dataset.create_and_management')
  const {
    data,
    isLoading,
    isFetching,
    isFetchingNextPage,
    isFetchNextPageError,
    fetchNextPage,
    hasNextPage,
  } = useInfiniteQuery(
    consoleQuery.datasets.get.infiniteOptions({
      input: (page: number) => ({ query: { page } }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      initialPageParam: 1,
      enabled: isShow,
      staleTime: 0,
      refetchOnMount: 'always',
    }),
  )
  const datasets = useMemo(() => {
    const pages = data?.pages || []
    return pages.flatMap((page) =>
      page.data.filter((item) => item.indexing_technique || item.provider === 'external'),
    )
  }, [data])
  const datasetMap = useMemo(() => new Map(datasets.map((item) => [item.id, item])), [datasets])
  const selected = useMemo(() => {
    return selectedIdsInModal.map(
      (id) => datasetMap.get(id) || ({ id } as DatasetDetailWithPartialMembersResponse),
    )
  }, [datasetMap, selectedIdsInModal])
  const hasLoadableNextPage = hasNextPage && !isFetchNextPageError
  const hasNoData = !isLoading && datasets.length === 0 && !hasLoadableNextPage

  const listRef = useRef<HTMLDivElement>(null)

  const toggleSelect = (dataSet: DatasetDetailWithPartialMembersResponse) => {
    setSelectedIdsInModal((prev) => {
      const isSelected = prev.includes(dataSet.id)
      if (isSelected) return prev.filter((id) => id !== dataSet.id)

      return canSelectMulti ? [...prev, dataSet.id] : [dataSet.id]
    })
  }

  const handleSelect = () => {
    onSelect(selected)
  }

  const handleClose = useCallback(() => {
    setSelectedIdsInModal(selectedIds)
    onClose()
  }, [onClose, selectedIds])

  const handleOpenChange = useCallback(
    (open: boolean) => {
      if (!open) handleClose()
    },
    [handleClose],
  )

  return (
    <Dialog modal={modal} open={isShow} onOpenChange={handleOpenChange}>
      <DialogContent backdropProps={{ forceRender: true }} className="w-100">
        <DialogHeader>
          <DialogTitle>
            {t(($) => $['feature.dataSet.selectTitle'], { ns: 'appDebug' })}
          </DialogTitle>
          <DialogHeaderCloseButton aria-label={t(($) => $['operation.close'], { ns: 'common' })} />
        </DialogHeader>
        <DialogBody>
          {isLoading && datasets.length === 0 && (
            <div className="flex h-50">
              <LoadingPlaceholder />
            </div>
          )}

          {hasNoData && (
            <div className="flex h-32 items-center justify-center space-x-1 rounded-lg border border-divider-subtle bg-components-panel-on-panel-item-bg text-[13px]">
              <span className="text-text-tertiary">
                {t(($) => $['feature.dataSet.noDataSet'], { ns: 'appDebug' })}
              </span>
              {canCreateDataset && (
                <TextLink render={<Link href="/datasets/create" />} className="font-normal">
                  {t(($) => $['feature.dataSet.toCreate'], { ns: 'appDebug' })}
                </TextLink>
              )}
            </div>
          )}

          {(datasets.length > 0 || hasLoadableNextPage) && (
            <>
              <div ref={listRef} className="max-h-71.5 space-y-1 overflow-y-auto">
                {datasets.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    disabled={!item.embedding_available}
                    className={cn(
                      'flex h-10 w-full items-center rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2 text-start shadow-xs outline-hidden hover:border-components-panel-border hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-sm focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                      selectedIdsInModal.includes(item.id) &&
                        'border-[1.5px] border-components-option-card-option-selected-border bg-state-accent-hover shadow-xs hover:border-components-option-card-option-selected-border hover:bg-state-accent-hover hover:shadow-xs',
                      !item.embedding_available &&
                        'cursor-default hover:border-components-panel-border-subtle hover:bg-components-panel-on-panel-item-bg hover:shadow-xs',
                    )}
                    onClick={() => toggleSelect(item)}
                  >
                    <div className="me-1 flex grow items-center overflow-hidden">
                      <div className={cn('me-2', !item.embedding_available && 'opacity-30')}>
                        <AppIcon size="tiny" icon={item.icon_info} />
                      </div>
                      <div
                        className={cn(
                          'max-w-50 truncate text-[13px] font-medium text-text-secondary',
                          !item.embedding_available && 'max-w-30! opacity-30',
                        )}
                      >
                        {item.name}
                      </div>
                      {!item.embedding_available && (
                        <Badge size="md" className="ms-1">
                          {t(($) => $.unavailable, { ns: 'dataset' })}
                        </Badge>
                      )}
                    </div>
                    {item.is_multimodal && (
                      <div className="me-1 shrink-0">
                        <FeatureIcon feature={ModelFeatureEnum.vision} />
                      </div>
                    )}
                    {!!item.indexing_technique && (
                      <Badge>
                        {formatIndexingTechniqueAndMethod(
                          item.indexing_technique,
                          item.retrieval_model_dict?.search_method,
                        )}
                      </Badge>
                    )}
                    {item.provider === 'external' && (
                      <Badge>{t(($) => $.externalTag, { ns: 'dataset' })}</Badge>
                    )}
                  </button>
                ))}
                {isFetchingNextPage && (
                  <div className="flex w-full items-center justify-center">
                    <Spinner aria-label={t(($) => $.loading, { ns: 'common' })} />
                  </div>
                )}
                {hasLoadableNextPage && (
                  <InfiniteScrollSentinel
                    canLoadMore={!isFetching}
                    onLoadMore={() => {
                      void fetchNextPage({ cancelRefetch: false })
                    }}
                    preloadDistance={100}
                    scrollContainerRef={listRef}
                  />
                )}
              </div>
            </>
          )}
        </DialogBody>
        {!isLoading && (
          <DialogFooter>
            <div className="me-auto text-sm font-medium text-text-secondary">
              {selected.length > 0 &&
                `${selected.length} ${t(($) => $['feature.dataSet.selected'], { ns: 'appDebug' })}`}
            </div>
            <Button onClick={handleClose}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </Button>
            <Button variant="primary" onClick={handleSelect} disabled={datasets.length === 0}>
              {t(($) => $['operation.add'], { ns: 'common' })}
            </Button>
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  )
}
export default memo(SelectDataSet)
