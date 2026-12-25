import type {
  SegmentListFullScreenContextValue,
  SegmentListSelectionContextValue,
} from './segment-list-context'
import type { SegmentImportStatus } from '@/types/dataset'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Separator } from '@langgenius/dify-ui/separator'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  Pagination,
  PaginationContent,
  PaginationNavigation,
  PaginationNext,
  PaginationPageJump,
  PaginationPageList,
  PaginationPageSize,
  PaginationPrevious,
} from '@/app/components/base/pagination'
import { useDocumentContext } from '../context'
import BatchAction from './common/batch-action'
import { DrawerGroup } from './components/drawer-group'
import MenuBar from './components/menu-bar'
import { FullDocModeContent, GeneralModeContent } from './components/segment-list-content'
import { useChildSegmentData } from './hooks/use-child-segment-data'
import { useModalState } from './hooks/use-modal-state'
import { useSearchFilter } from './hooks/use-search-filter'
import { useSegmentListData } from './hooks/use-segment-list-data'
import {
  mergeCurrentPageSelectedSegmentIds,
  useSegmentSelection,
} from './hooks/use-segment-selection'
import {
  SegmentListCollapsedContext,
  SegmentListFullScreenContext,
  SegmentListSelectionContext,
} from './segment-list-context'

const DEFAULT_LIMIT = 10

type ICompletedProps = {
  embeddingAvailable: boolean
  showNewSegmentModal: boolean
  onNewSegmentModalChange: (state: boolean) => void
  importStatus: SegmentImportStatus | undefined
  archived?: boolean
}

/**
 * Embedding done, show list of all segments
 * Support search and filter
 */
const Completed = ({
  embeddingAvailable,
  showNewSegmentModal,
  onNewSegmentModalChange,
  importStatus,
  archived,
}: ICompletedProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const docForm = useDocumentContext((s) => s.docForm)
  const canEdit = useDocumentContext((s) => s.canEdit)

  // Pagination state
  const [currentPage, setCurrentPage] = useState(1)
  const [limit, setLimit] = useState(DEFAULT_LIMIT)

  // Search and filter state
  const searchFilter = useSearchFilter({
    onPageChange: setCurrentPage,
  })

  // Modal state
  const modalState = useModalState({
    showNewSegmentModal,
    onNewSegmentModalChange,
  })

  // Selection state
  const selectionState = useSegmentSelection()

  // Segment list data
  const segmentListDataHook = useSegmentListData({
    searchValue: searchFilter.searchValue,
    selectedStatus: searchFilter.selectedStatus,
    selectedSegmentIds: selectionState.selectedSegmentIds,
    importStatus,
    currentPage,
    limit,
    onCloseSegmentDetail: modalState.onCloseSegmentDetail,
    clearSelection: selectionState.clearSelection,
  })

  const segmentIds = useMemo(
    () => segmentListDataHook.segments.map((segment) => segment.id),
    [segmentListDataHook.segments],
  )
  const currentPageSegmentIdSet = useMemo(() => new Set(segmentIds), [segmentIds])
  const { selectedSegmentIds, onSelectedSegmentIdsChange } = selectionState
  const currentPageSelectedSegmentIds = useMemo(() => {
    return selectedSegmentIds.filter((segmentId) => currentPageSegmentIdSet.has(segmentId))
  }, [currentPageSegmentIdSet, selectedSegmentIds])
  const handleCurrentPageSelectedSegmentIdsChange = useCallback(
    (nextCurrentPageSelectedSegmentIds: string[]) => {
      onSelectedSegmentIdsChange(
        mergeCurrentPageSelectedSegmentIds({
          selectedSegmentIds,
          currentPageSegmentIds: segmentIds,
          nextCurrentPageSelectedSegmentIds,
        }),
      )
    },
    [segmentIds, selectedSegmentIds, onSelectedSegmentIdsChange],
  )

  // Child segment data
  const childSegmentDataHook = useChildSegmentData({
    searchValue: searchFilter.searchValue,
    currentPage,
    limit,
    segments: segmentListDataHook.segments,
    currChunkId: modalState.currChunkId,
    isFullDocMode: segmentListDataHook.isFullDocMode,
    onCloseChildSegmentDetail: modalState.onCloseChildSegmentDetail,
    updateSegmentInCache: segmentListDataHook.updateSegmentInCache,
  })

  // Compute total for pagination
  const paginationTotal = useMemo(() => {
    if (segmentListDataHook.isFullDocMode)
      return childSegmentDataHook.childChunkListData?.total || 0
    return segmentListDataHook.segmentListData?.total || 0
  }, [
    segmentListDataHook.isFullDocMode,
    childSegmentDataHook.childChunkListData,
    segmentListDataHook.segmentListData,
  ])
  const totalPages = Math.max(Math.ceil(paginationTotal / limit), 1)

  // Handle page change
  const handlePageChange = useCallback((page: number) => {
    setCurrentPage(page)
  }, [])

  // Context values split by update slice to avoid re-rendering unrelated subtrees
  const fullScreenContextValue = useMemo<SegmentListFullScreenContextValue>(
    () => ({
      fullScreen: modalState.fullScreen,
      toggleFullScreen: modalState.toggleFullScreen,
    }),
    [modalState.fullScreen, modalState.toggleFullScreen],
  )
  const selectionContextValue = useMemo<SegmentListSelectionContextValue>(
    () => ({
      currSegment: modalState.currSegment,
      currChildChunk: modalState.currChildChunk,
    }),
    [modalState.currSegment, modalState.currChildChunk],
  )

  return (
    <SegmentListCollapsedContext value={modalState.isCollapsed}>
      <SegmentListFullScreenContext value={fullScreenContextValue}>
        <SegmentListSelectionContext value={selectionContextValue}>
          {/* Segment list */}
          {segmentListDataHook.isFullDocMode ? (
            <FullDocModeContent
              segments={segmentListDataHook.segments}
              childSegments={childSegmentDataHook.childSegments}
              isLoadingSegmentList={segmentListDataHook.isLoadingSegmentList}
              isLoadingChildSegmentList={childSegmentDataHook.isLoadingChildSegmentList}
              isPlaceholderChildSegmentList={childSegmentDataHook.isPlaceholderChildSegmentList}
              currSegmentId={
                modalState.currSegment.showModal ? modalState.currSegment.segInfo?.id : undefined
              }
              onClickCard={modalState.onClickCard}
              onDeleteChildChunk={childSegmentDataHook.onDeleteChildChunk}
              handleInputChange={searchFilter.handleInputChange}
              handleAddNewChildChunk={modalState.handleAddNewChildChunk}
              onClickSlice={modalState.onClickSlice}
              archived={archived}
              childChunkTotal={childSegmentDataHook.childChunkListData?.total || 0}
              inputValue={searchFilter.inputValue}
              onClearFilter={searchFilter.onClearFilter}
            />
          ) : (
            <CheckboxGroup
              aria-label={t(($) => $['segment.chunk'], { ns: 'datasetDocuments' })}
              value={currentPageSelectedSegmentIds}
              onValueChange={(nextSegmentIds) =>
                handleCurrentPageSelectedSegmentIdsChange(nextSegmentIds)
              }
              allValues={segmentIds}
              className="flex min-h-0 grow flex-col"
            >
              <MenuBar
                hasSelectableSegments={segmentIds.length > 0}
                isLoading={segmentListDataHook.isLoadingSegmentList}
                totalText={segmentListDataHook.totalText}
                statusList={searchFilter.statusList}
                selectDefaultValue={searchFilter.selectDefaultValue}
                onChangeStatus={searchFilter.onChangeStatus}
                inputValue={searchFilter.inputValue}
                onInputChange={searchFilter.handleInputChange}
                isCollapsed={modalState.isCollapsed}
                toggleCollapsed={modalState.toggleCollapsed}
              />
              <GeneralModeContent
                segmentListRef={segmentListDataHook.segmentListRef}
                embeddingAvailable={embeddingAvailable}
                isLoadingSegmentList={segmentListDataHook.isLoadingSegmentList}
                isPlaceholderSegmentList={segmentListDataHook.isPlaceholderSegmentList}
                segments={segmentListDataHook.segments}
                onChangeSwitch={segmentListDataHook.onChangeSwitch}
                onDelete={segmentListDataHook.onDelete}
                onClickCard={modalState.onClickCard}
                archived={archived}
                onDeleteChildChunk={childSegmentDataHook.onDeleteChildChunk}
                handleAddNewChildChunk={modalState.handleAddNewChildChunk}
                onClickSlice={modalState.onClickSlice}
                onClearFilter={searchFilter.onClearFilter}
              />
            </CheckboxGroup>
          )}

          {/* Pagination */}
          <Separator
            decorative
            orientation="horizontal"
            className="mx-6 my-0 w-auto bg-divider-subtle"
          />
          <Pagination page={currentPage} totalPages={totalPages} onPageChange={handlePageChange}>
            <PaginationContent>
              <PaginationNavigation>
                <PaginationPrevious />
                <PaginationPageJump />
                <PaginationNext />
              </PaginationNavigation>
              <PaginationPageList />
              <PaginationPageSize value={limit} options={[10, 25, 50]} onValueChange={setLimit} />
            </PaginationContent>
          </Pagination>

          {/* Drawer Group - only render when docForm is available */}
          {docForm && (
            <DrawerGroup
              currSegment={modalState.currSegment}
              onCloseSegmentDetail={modalState.onCloseSegmentDetail}
              onSegmentDetailOpenChangeComplete={modalState.onSegmentDetailOpenChangeComplete}
              onUpdateSegment={segmentListDataHook.handleUpdateSegment}
              showNewSegmentModal={showNewSegmentModal}
              onCloseNewSegmentModal={modalState.onCloseNewSegmentModal}
              onSaveNewSegment={segmentListDataHook.resetList}
              viewNewlyAddedChunk={segmentListDataHook.viewNewlyAddedChunk}
              currChildChunk={modalState.currChildChunk}
              currChunkId={modalState.currChunkId}
              onCloseChildSegmentDetail={modalState.onCloseChildSegmentDetail}
              onChildSegmentDetailOpenChangeComplete={
                modalState.onChildSegmentDetailOpenChangeComplete
              }
              onNewChunkOpenChangeComplete={modalState.onNewChunkOpenChangeComplete}
              onUpdateChildChunk={childSegmentDataHook.handleUpdateChildChunk}
              showNewChildSegmentModal={modalState.showNewChildSegmentModal}
              onCloseNewChildChunkModal={modalState.onCloseNewChildChunkModal}
              onSaveNewChildChunk={childSegmentDataHook.onSaveNewChildChunk}
              viewNewlyAddedChildChunk={childSegmentDataHook.viewNewlyAddedChildChunk}
              fullScreen={modalState.fullScreen}
              docForm={docForm}
            />
          )}

          {/* Batch Action Buttons */}
          {selectionState.selectedSegmentIds.length > 0 && (
            <BatchAction
              className="absolute inset-s-0 bottom-16 z-20"
              selectedIds={selectionState.selectedSegmentIds}
              disabled={!canEdit}
              onBatchEnable={() => segmentListDataHook.onChangeSwitch(true, '')}
              onBatchDisable={() => segmentListDataHook.onChangeSwitch(false, '')}
              onBatchDelete={() => segmentListDataHook.onDelete('')}
              onCancel={selectionState.onCancelBatchOperation}
            />
          )}
        </SegmentListSelectionContext>
      </SegmentListFullScreenContext>
    </SegmentListCollapsedContext>
  )
}

export default Completed
