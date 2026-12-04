import type {
  ChildChunkResponse,
  SegmentResponse,
} from '@dify/contracts/api/console/datasets/types.gen'
import type { FC } from 'react'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Separator } from '@langgenius/dify-ui/separator'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { RiDeleteBinLine, RiEditLine } from '@remixicon/react'
import * as React from 'react'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import Badge from '@/app/components/base/badge'
import ImageList from '@/app/components/datasets/common/image-list'
import { ChunkingMode } from '@/models/datasets'
import { formatNumber } from '@/utils/format'
import { isAfter } from '@/utils/time'
import StatusItem from '../../../status-item'
import { useDocumentContext } from '../../context'
import ChildSegmentList from '../child-segment-list'
import Dot from '../common/dot'
import { SegmentIndexTag } from '../common/segment-index-tag'
import SummaryLabel from '../common/summary-label'
import Tag from '../common/tag'
import ParentChunkCardSkeleton from '../skeleton/parent-chunk-card-skeleton'
import ChunkContent from './chunk-content'

type ISegmentCardProps = {
  loading: boolean
  detail?: SegmentResponse & { document?: { name: string }; status?: string }
  onClick?: () => void
  onChangeSwitch?: (enabled: boolean, segId?: string) => Promise<void>
  onDelete?: (segId: string) => Promise<void>
  onDeleteChildChunk?: (segId: string, childChunkId: string) => Promise<void>
  handleAddNewChildChunk?: (parentChunkId: string) => void
  onClickSlice?: (childChunk: ChildChunkResponse) => void
  onClickEdit?: () => void
  className?: string
  archived?: boolean
  embeddingAvailable?: boolean
  focused: {
    segmentIndex: boolean
    segmentContent: boolean
  }
}

const SegmentCard: FC<ISegmentCardProps> = ({
  detail = { status: '' },
  onClick,
  onChangeSwitch,
  onDelete,
  onDeleteChildChunk,
  handleAddNewChildChunk,
  onClickSlice,
  onClickEdit,
  loading = true,
  className = '',
  archived,
  embeddingAvailable,
  focused,
}) => {
  const { t } = useTranslation(['common', 'dataset', 'datasetDocuments'])
  const {
    id,
    position,
    enabled,
    content,
    sign_content,
    word_count,
    hit_count,
    answer,
    summary,
    keywords,
    child_chunks = [],
    created_at,
    updated_at,
    attachments = [],
  } = detail as Required<ISegmentCardProps>['detail']
  const [showModal, setShowModal] = useState(false)
  const docForm = useDocumentContext((s) => s.docForm)
  const parentMode = useDocumentContext((s) => s.parentMode)
  const canEdit = useDocumentContext((s) => s.canEdit)

  const isGeneralMode = useMemo(() => {
    return docForm === ChunkingMode.text
  }, [docForm])

  const isParentChildMode = useMemo(() => {
    return docForm === ChunkingMode.parentChild
  }, [docForm])

  const isParagraphMode = useMemo(() => {
    return docForm === ChunkingMode.parentChild && parentMode === 'paragraph'
  }, [docForm, parentMode])

  const isFullDocMode = useMemo(() => {
    return docForm === ChunkingMode.parentChild && parentMode === 'full-doc'
  }, [docForm, parentMode])

  const chunkEdited = useMemo(() => {
    if (docForm === ChunkingMode.parentChild && parentMode === 'full-doc') return false
    return isAfter(updated_at * 1000, created_at * 1000)
  }, [docForm, parentMode, updated_at, created_at])

  const contentOpacity = useMemo(() => {
    return enabled || focused.segmentContent ? '' : 'opacity-50 group-hover/card:opacity-100'
  }, [enabled, focused.segmentContent])

  const handleClickCard = useCallback(() => {
    if (docForm !== ChunkingMode.parentChild || parentMode !== 'full-doc') onClick?.()
  }, [docForm, parentMode, onClick])

  const wordCountText = useMemo(() => {
    const total = formatNumber(word_count)
    return `${total} ${t(($) => $['segment.characters'], { ns: 'datasetDocuments', count: word_count })}`
  }, [word_count, t])

  const labelPrefix = useMemo(() => {
    return isParentChildMode
      ? t(($) => $['segment.parentChunk'], { ns: 'datasetDocuments' })
      : t(($) => $['segment.chunk'], { ns: 'datasetDocuments' })
  }, [isParentChildMode, t])

  const images = useMemo(() => {
    return attachments.map((attachment) => ({
      name: attachment.name,
      // An unknown MIME type is empty, as in File.type.
      mimeType: attachment.mime_type ?? '',
      sourceUrl: attachment.source_url,
      size: attachment.size,
      extension: attachment.extension,
    }))
  }, [attachments])

  if (loading) return <ParentChunkCardSkeleton />

  const segmentIndex = (
    <SegmentIndexTag
      className={cn(contentOpacity)}
      iconClassName={focused.segmentIndex ? 'text-text-accent' : ''}
      labelClassName={focused.segmentIndex ? 'text-text-accent' : ''}
      positionId={position}
      label={isFullDocMode ? labelPrefix : ''}
      labelPrefix={labelPrefix}
    />
  )

  return (
    // oxlint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions -- Dedicated chunk-detail and view-more buttons expose keyboard activation while non-interactive card surface clicks also open details.
    <div
      data-testid="segment-card"
      className={cn(
        'chunk-card group/card w-full rounded-xl px-3',
        isFullDocMode ? '' : 'pt-2.5 pb-2 hover:bg-dataset-chunk-detail-card-hover-bg',
        focused.segmentContent ? 'bg-dataset-chunk-detail-card-hover-bg' : '',
        className,
      )}
      onClick={isFullDocMode ? undefined : handleClickCard}
    >
      <div className="relative flex h-5 items-center justify-between">
        <>
          <div className="flex items-center gap-x-2">
            {isFullDocMode ? (
              segmentIndex
            ) : (
              <button
                type="button"
                aria-label={`${labelPrefix}-${String(position).padStart(2, '0')} ${t(($) => $['segment.chunkDetail'], { ns: 'datasetDocuments' })}`}
                className="rounded-sm border-0 bg-transparent p-0 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                onClick={(event) => {
                  event.stopPropagation()
                  handleClickCard()
                }}
              >
                {segmentIndex}
              </button>
            )}
            <Dot />
            <div className={cn('system-xs-medium text-text-tertiary', contentOpacity)}>
              {wordCountText}
            </div>
            <Dot />
            <div
              className={cn('system-xs-medium text-text-tertiary', contentOpacity)}
            >{`${formatNumber(hit_count)} ${t(($) => $['segment.hitCount'], { ns: 'datasetDocuments' })}`}</div>
            {chunkEdited && (
              <>
                <Dot />
                <Badge
                  text={t(($) => $['segment.edited'], { ns: 'datasetDocuments' }) as string}
                  uppercase
                  className={contentOpacity}
                />
              </>
            )}
          </div>
          {!isFullDocMode ? (
            <div className="flex items-center">
              <StatusItem
                status={enabled ? 'enabled' : 'disabled'}
                reverse
                textCls="text-text-tertiary system-xs-regular"
              />
              {embeddingAvailable && (
                <div className="absolute -inset-e-2.5 -top-2 z-20 hidden items-center gap-x-0.5 rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-1 shadow-md backdrop-blur-[5px] group-focus-within/card:flex group-hover/card:flex">
                  {!archived && (
                    <>
                      <Tooltip>
                        <TooltipTrigger
                          render={
                            <IconButton
                              aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
                              disabled={!canEdit}
                              onClick={(e) => {
                                e.stopPropagation()
                                onClickEdit?.()
                              }}
                            >
                              <RiEditLine className="size-4" aria-hidden="true" />
                            </IconButton>
                          }
                        />
                        <TooltipContent>
                          {t(($) => $['operation.edit'], { ns: 'common' })}
                        </TooltipContent>
                      </Tooltip>
                      <Tooltip>
                        <TooltipTrigger
                          render={
                            <IconButton
                              aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                              tone="destructive"
                              disabled={!canEdit}
                              onClick={(e) => {
                                e.stopPropagation()
                                setShowModal(true)
                              }}
                            >
                              <RiDeleteBinLine className="size-4" aria-hidden="true" />
                            </IconButton>
                          }
                        />
                        <TooltipContent>
                          {t(($) => $['operation.delete'], { ns: 'common' })}
                        </TooltipContent>
                      </Tooltip>
                      <Separator decorative orientation="vertical" className="mx-2 h-3.5" />
                    </>
                  )}
                  <div
                    role="presentation"
                    className="flex items-center"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <Switch
                      size="md"
                      aria-label={t(($) => $['batchAction.enable'], { ns: 'dataset' })}
                      disabled={!canEdit || archived || detail?.status !== 'completed'}
                      checked={enabled}
                      onCheckedChange={async (val) => {
                        await onChangeSwitch?.(val, id)
                      }}
                    />
                  </div>
                </div>
              )}
            </div>
          ) : null}
        </>
      </div>
      <ChunkContent
        detail={{
          answer: answer ?? undefined,
          content,
          sign_content,
        }}
        isFullDocMode={isFullDocMode}
        className={contentOpacity}
      />
      {images.length > 0 && <ImageList images={images} size="md" className="py-1" />}
      {summary && <SummaryLabel summary={summary} className="mt-2" />}
      {isGeneralMode && (
        <div className={cn('flex flex-wrap items-center gap-2 py-1.5', contentOpacity)}>
          {keywords?.map((keyword) => (
            <Tag key={keyword} text={keyword} />
          ))}
        </div>
      )}
      {isFullDocMode ? (
        <button
          type="button"
          className="mt-0.5 mb-2 border-none bg-transparent p-0 text-start system-xs-semibold-uppercase text-text-accent"
          onClick={() => onClick?.()}
        >
          {t(($) => $['operation.viewMore'], { ns: 'common' })}
        </button>
      ) : null}
      {isParagraphMode && child_chunks.length > 0 && (
        <ChildSegmentList
          parentChunkId={id}
          childChunks={child_chunks}
          enabled={enabled}
          onDelete={onDeleteChildChunk}
          handleAddNewChildChunk={handleAddNewChildChunk}
          onClickSlice={onClickSlice}
          focused={focused.segmentContent}
        />
      )}
      <AlertDialog open={showModal} onOpenChange={(open) => !open && setShowModal(false)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(($) => $['segment.delete'], { ns: 'datasetDocuments' })}
            </AlertDialogTitle>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              disabled={!canEdit}
              onClick={async () => {
                await onDelete?.(id)
              }}
            >
              {t(($) => $['operation.sure'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

export default React.memo(SegmentCard)
