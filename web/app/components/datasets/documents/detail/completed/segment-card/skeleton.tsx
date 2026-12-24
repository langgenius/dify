import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDotSkeleton } from '@langgenius/dify-ui/status-dot'
import { useTranslation } from 'react-i18next'
import { MarkdownSkeleton } from '@/app/components/base/markdown'
import { ChunkingMode } from '@/models/datasets'
import { useDocumentContext } from '../../context'
import { SegmentIndexTag } from '../common/segment-index-tag'

export function SegmentCardSkeleton() {
  const docForm = useDocumentContext((s) => s.docForm)
  const parentMode = useDocumentContext((s) => s.parentMode)

  return (
    <div className="w-full px-3 pt-2.5 pb-2">
      <div className="flex h-5 items-center justify-between">
        <div className="flex items-center gap-x-4">
          <SkeletonText className="w-18 system-xs-medium" />
          <SkeletonText className="w-24 system-xs-medium" />
          <SkeletonText className="w-24 system-xs-medium" />
        </div>
        <div className="flex items-center gap-x-2">
          <SkeletonText className="w-12 system-xs-regular" />
          <StatusDotSkeleton />
        </div>
      </div>
      {docForm === ChunkingMode.qa ? (
        <MarkdownSkeleton className="body-md-regular">
          <SkeletonText className="w-2/3" />
          <SkeletonText className="w-full" />
          <SkeletonText className="w-2/3" />
        </MarkdownSkeleton>
      ) : (
        <MarkdownSkeleton className="mt-0.5!">
          <SkeletonText className="w-full" />
          <SkeletonText className="w-2/3" />
        </MarkdownSkeleton>
      )}
      {docForm === ChunkingMode.text && <div className="py-1.5" />}
      {docForm === ChunkingMode.parentChild && parentMode === 'paragraph' && (
        <div className="flex pt-1 pb-2">
          <Skeleton className="h-7 w-40 rounded-lg" />
        </div>
      )}
    </div>
  )
}

export function ParentChunkCardSkeleton() {
  const { t } = useTranslation(['common', 'datasetDocuments'])

  return (
    <div className="w-full px-3">
      <div className="flex h-5 items-center gap-x-4">
        <SegmentIndexTag label={t(($) => $['segment.parentChunk'], { ns: 'datasetDocuments' })} />
        <SkeletonText className="w-24 system-xs-medium" />
        <SkeletonText className="w-24 system-xs-medium" />
      </div>
      <MarkdownSkeleton className="mt-0.5!">
        <SkeletonText className="w-full" />
        <SkeletonText className="w-full" />
        <SkeletonText className="w-2/3" />
      </MarkdownSkeleton>
      <button
        type="button"
        disabled
        className="mt-0.5 mb-2 border-none bg-transparent p-0 text-start system-xs-semibold-uppercase text-components-button-secondary-accent-text-disabled"
      >
        {t(($) => $['operation.viewMore'], { ns: 'common' })}
      </button>
    </div>
  )
}
