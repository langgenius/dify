import type { ComponentProps, PropsWithChildren } from 'react'
import type { QA } from '@/models/datasets'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'

type ChunkLabelProps = {
  label: string
  characterCount: number
}

const ChunkLabel = (props: ChunkLabelProps) => {
  const { label, characterCount } = props
  return (
    <div className="flex items-center text-xs font-medium text-text-tertiary">
      <span aria-hidden className="i-custom-public-knowledge-selection-mod size-2.5" />
      <p className="ms-0.5 flex gap-2">
        <span>{label}</span>
        <span>·</span>
        <span>{`${characterCount} characters`}</span>
      </p>
    </div>
  )
}

type ChunkContainerProps = ChunkLabelProps & PropsWithChildren

export const ChunkContainer = (props: ChunkContainerProps) => {
  const { label, characterCount, children } = props
  return (
    <div className="space-y-2">
      <ChunkLabel label={label} characterCount={characterCount} />
      <div className="body-md-regular text-text-secondary">{children}</div>
    </div>
  )
}

type ChunkListSkeletonProps = Omit<ComponentProps<'div'>, 'children' | 'className'>

export const ChunkListSkeleton = (props: ChunkListSkeletonProps) => {
  return (
    <div {...props} className="size-full space-y-6 overflow-hidden">
      {Array.from({ length: 10 }, (_, index) => (
        <div key={index} className="space-y-2">
          <SkeletonText className="w-48 text-xs" />
          <div>
            <SkeletonText className="w-full body-md-regular" />
            <SkeletonText className="w-full body-md-regular" />
            <SkeletonText className="w-3/4 body-md-regular" />
          </div>
        </div>
      ))}
    </div>
  )
}

type QAPreviewProps = {
  qa: QA
}

export const QAPreview = (props: QAPreviewProps) => {
  const { qa } = props
  return (
    <div className="flex flex-col gap-y-2">
      <div className="flex gap-x-1">
        <span className="shrink-0 text-[13px] leading-5 font-medium text-text-tertiary">Q</span>
        <p className="body-md-regular text-text-secondary">{qa.question}</p>
      </div>
      <div className="flex gap-x-1">
        <span className="shrink-0 text-[13px] leading-5 font-medium text-text-tertiary">A</span>
        <p className="body-md-regular text-text-secondary">{qa.answer}</p>
      </div>
    </div>
  )
}
