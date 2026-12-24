import type { ChildChunkResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { formatNumber } from '@/utils/format'
import { EditSlice } from '../../../formatted-text/flavours/edit-slice'
import { FormattedText } from '../../../formatted-text/formatted'
import { useDocumentContext } from '../context'
import Empty from './common/empty'
import { useSegmentListContext } from './segment-list-context'

type IChildSegmentCardProps = {
  childChunks: ChildChunkResponse[]
  parentChunkId: string
  handleInputChange?: (value: string) => void
  handleAddNewChildChunk?: (parentChunkId: string) => void
  enabled: boolean
  onDelete?: (segId: string, childChunkId: string) => Promise<void>
  onClickSlice?: (childChunk: ChildChunkResponse) => void
  total?: number
  inputValue?: string
  onClearFilter?: () => void
  isLoading?: boolean
  isPlaceholderData?: boolean
  focused?: boolean
}

function computeTotalInfo(
  isFullDocMode: boolean,
  isSearching: boolean,
  total: number | undefined,
  childChunksLength: number,
): {
  displayText: string
  count: number
  translationKey: 'segment.searchResults' | 'segment.childChunks'
} {
  if (isSearching) {
    const count = total ?? 0
    return {
      displayText: count === 0 ? '--' : String(formatNumber(count)),
      count,
      translationKey: 'segment.searchResults',
    }
  }

  if (isFullDocMode) {
    const count = total ?? 0
    return {
      displayText: count === 0 ? '--' : String(formatNumber(count)),
      count,
      translationKey: 'segment.childChunks',
    }
  }

  return {
    displayText: String(formatNumber(childChunksLength)),
    count: childChunksLength,
    translationKey: 'segment.childChunks',
  }
}

type CollapseIconProps = {
  isParagraphMode: boolean
  collapsed: boolean
}

const CollapseIcon = ({ isParagraphMode, collapsed }: CollapseIconProps) => {
  if (!isParagraphMode) return null

  return (
    <span
      aria-hidden="true"
      className={cn(
        'me-0.5 size-4 text-text-secondary',
        collapsed ? 'i-ri-arrow-right-s-line opacity-50' : 'i-ri-arrow-down-s-line',
      )}
    />
  )
}

type ChildChunkItemProps = {
  childChunk: ChildChunkResponse
  isFocused: boolean
  isFullDocMode: boolean
  canEdit?: boolean
  onDelete?: (segId: string, childChunkId: string) => Promise<void>
  onClickSlice?: (childChunk: ChildChunkResponse) => void
}

const ChildChunkItem = ({
  childChunk,
  isFocused,
  isFullDocMode,
  canEdit,
  onDelete,
  onClickSlice,
}: ChildChunkItemProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments'])

  const isEdited = childChunk.updated_at !== childChunk.created_at
  const label = isEdited
    ? `C-${childChunk.position} · ${t(($) => $['segment.edited'], { ns: 'datasetDocuments' })}`
    : `C-${childChunk.position}`

  return (
    <EditSlice
      label={label}
      text={childChunk.content}
      onDelete={() => onDelete?.(childChunk.segment_id, childChunk.id)}
      deleteDisabled={!canEdit}
      className="child-chunk"
      labelClassName={isFocused ? 'bg-state-accent-solid text-text-primary-on-surface' : ''}
      labelInnerClassName="text-[10px] font-semibold align-bottom leading-6"
      contentClassName={cn(
        'leading-6!',
        isFocused ? 'bg-state-accent-hover-alt text-text-primary' : 'text-text-secondary',
      )}
      showDivider={false}
      onClick={(e) => {
        e.stopPropagation()
        onClickSlice?.(childChunk)
      }}
      offsetOptions={({ rects }) => ({
        mainAxis: isFullDocMode ? -rects.floating.width : 12 - rects.floating.width,
        crossAxis: (20 - rects.floating.height) / 2,
      })}
    />
  )
}

const ChildSegmentList = ({
  childChunks,
  parentChunkId,
  handleInputChange,
  handleAddNewChildChunk,
  enabled,
  onDelete,
  onClickSlice,
  total,
  inputValue,
  onClearFilter,
  isLoading,
  isPlaceholderData,
  focused = false,
}: IChildSegmentCardProps) => {
  const { t } = useTranslation(['common', 'datasetDocuments'])
  const parentMode = useDocumentContext((s) => s.parentMode)
  const canEdit = useDocumentContext((s) => s.canEdit)
  const currChildChunk = useSegmentListContext((s) => s.currChildChunk)

  const [collapsed, setCollapsed] = useState(true)

  const isParagraphMode = parentMode === 'paragraph'
  const isFullDocMode = parentMode === 'full-doc'
  const isSearching = inputValue !== '' && isFullDocMode
  const contentOpacity = enabled || focused ? '' : 'opacity-50 group-hover/card:opacity-100'
  const { displayText, count, translationKey } = computeTotalInfo(
    isFullDocMode,
    isSearching,
    total,
    childChunks.length,
  )
  const totalText = `${displayText} ${t(($) => $[translationKey], { ns: 'datasetDocuments', count })}`

  const toggleCollapse = () => setCollapsed((prev) => !prev)
  const showContent = (isFullDocMode && !isLoading) || !collapsed
  const hoverVisibleClass = isParagraphMode ? 'hidden group-hover/card:inline-block' : ''

  const renderContent = () => {
    if (childChunks.length > 0) {
      return (
        <FormattedText
          className={cn('flex w-full flex-col leading-6!', isParagraphMode ? 'gap-y-2' : 'gap-y-3')}
        >
          {childChunks.map((childChunk) => (
            <ChildChunkItem
              key={childChunk.id}
              childChunk={childChunk}
              isFocused={
                currChildChunk?.showModal && currChildChunk.childChunkInfo?.id === childChunk.id
              }
              isFullDocMode={isFullDocMode}
              canEdit={canEdit}
              onDelete={onDelete}
              onClickSlice={onClickSlice}
            />
          ))}
        </FormattedText>
      )
    }
    // An empty result kept from the previous search says nothing about the next one.
    if (inputValue !== '' && !isPlaceholderData) {
      return (
        <div className="size-full">
          <Empty onClearFilter={onClearFilter!} />
        </div>
      )
    }
    return null
  }

  return (
    <div
      className={cn(
        'flex flex-col',
        contentOpacity,
        isParagraphMode ? 'pt-1 pb-2' : 'grow px-3',
        isFullDocMode && isLoading && 'overflow-y-hidden',
      )}
    >
      {isFullDocMode && <Separator orientation="horizontal" className="my-1 bg-divider-subtle" />}
      <div
        className={cn(
          'flex items-center justify-between',
          isFullDocMode && 'sticky inset-s-0 -top-2 bg-background-default pt-2 pb-3',
        )}
      >
        <div
          className={cn(
            'flex h-7 items-center rounded-lg ps-1 pe-3',
            isParagraphMode && collapsed && 'bg-dataset-child-chunk-expand-btn-bg',
            isFullDocMode && 'ps-0',
          )}
        >
          {isParagraphMode ? (
            <button
              type="button"
              aria-expanded={!collapsed}
              className="flex items-center rounded-md border-0 bg-transparent p-0 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={(event) => {
                event.stopPropagation()
                toggleCollapse()
              }}
            >
              <CollapseIcon isParagraphMode={isParagraphMode} collapsed={collapsed} />
              <span className="system-sm-semibold-uppercase text-text-secondary">{totalText}</span>
            </button>
          ) : (
            <div className="flex items-center">
              <CollapseIcon isParagraphMode={isParagraphMode} collapsed={collapsed} />
              <span className="system-sm-semibold-uppercase text-text-secondary">{totalText}</span>
            </div>
          )}
          <span
            className={cn('ps-1.5 text-xs font-medium text-text-quaternary', hoverVisibleClass)}
          >
            ·
          </span>
          <button
            type="button"
            className={cn(
              'px-1.5 py-1 system-xs-semibold-uppercase text-components-button-secondary-accent-text',
              hoverVisibleClass,
              isFullDocMode && isLoading && 'text-components-button-secondary-accent-text-disabled',
              !canEdit &&
                'cursor-not-allowed text-components-button-secondary-accent-text-disabled',
            )}
            onClick={(event) => {
              event.stopPropagation()
              handleAddNewChildChunk?.(parentChunkId)
            }}
            disabled={!canEdit || isLoading}
          >
            {t(($) => $['operation.add'], { ns: 'common' })}
          </button>
        </div>
        {isFullDocMode && (
          <SearchInput
            className="w-52!"
            value={inputValue ?? ''}
            onValueChange={(value) => handleInputChange?.(value)}
          />
        )}
      </div>
      {isLoading && <ChildSegmentListSkeleton />}
      {showContent && (
        <div
          aria-busy={isPlaceholderData || undefined}
          className={cn(
            'flex gap-x-0.5',
            isFullDocMode ? 'mb-6 grow' : 'items-center',
            isPlaceholderData && 'opacity-60 transition-opacity',
          )}
        >
          {isParagraphMode && (
            <div className="self-stretch">
              <Separator
                decorative
                orientation="vertical"
                className="mx-1.75 w-0.5 bg-text-accent-secondary"
              />
            </div>
          )}
          {renderContent()}
        </div>
      )}
    </div>
  )
}

function ChildSegmentListSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="relative z-10 flex w-full grow flex-col gap-y-3 overflow-y-hidden"
    >
      <div className="absolute inset-s-0 top-0 bottom-14 z-20 size-full bg-dataset-chunk-list-mask-bg" />
      {Array.from({ length: 15 }, (_, index) => (
        <div key={index}>
          <SkeletonText className="w-full text-sm leading-6" />
          <SkeletonText className="w-2/3 text-sm leading-6" />
        </div>
      ))}
    </div>
  )
}

export default ChildSegmentList
