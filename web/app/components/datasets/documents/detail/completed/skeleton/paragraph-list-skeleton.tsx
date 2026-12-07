import { CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
import { Separator } from '@langgenius/dify-ui/separator'
import * as React from 'react'
import {
  SkeletonContainer,
  SkeletonPoint,
  SkeletonRectangle,
  SkeletonRow,
} from '@/app/components/base/skeleton'

const CardSkelton = React.memo(() => {
  return (
    <SkeletonContainer className="gap-y-0 p-1 pb-2">
      <SkeletonContainer className="gap-y-0.5 px-2 pt-1.5">
        <SkeletonRow className="py-0.5">
          <SkeletonRectangle className="w-18 bg-text-quaternary" />
          <SkeletonPoint className="opacity-20" />
          <SkeletonRectangle className="w-24 bg-text-quaternary" />
          <SkeletonPoint className="opacity-20" />
          <SkeletonRectangle className="w-24 bg-text-quaternary" />
          <SkeletonRow className="grow justify-end gap-1">
            <SkeletonRectangle className="w-12 bg-text-quaternary" />
            <SkeletonRectangle className="mx-1 w-2 bg-text-quaternary" />
          </SkeletonRow>
        </SkeletonRow>
        <SkeletonRow className="py-0.5">
          <SkeletonRectangle className="w-full bg-text-quaternary" />
        </SkeletonRow>
        <SkeletonRow className="py-0.5">
          <SkeletonRectangle className="w-full bg-text-quaternary" />
        </SkeletonRow>
        <SkeletonRow className="py-0.5">
          <SkeletonRectangle className="w-2/3 bg-text-quaternary" />
        </SkeletonRow>
      </SkeletonContainer>
      <SkeletonContainer className="p-1 pb-2">
        <SkeletonRow>
          <SkeletonRow className="h-7 gap-x-0.5 rounded-lg bg-dataset-child-chunk-expand-btn-bg ps-1 pe-3">
            <span
              aria-hidden="true"
              className="i-ri-arrow-right-s-line size-4 text-text-secondary opacity-20"
            />
            <SkeletonRectangle className="w-32 bg-text-quaternary" />
          </SkeletonRow>
        </SkeletonRow>
      </SkeletonContainer>
    </SkeletonContainer>
  )
})

CardSkelton.displayName = 'CardSkelton'

const ParagraphListSkeleton = () => {
  return (
    <div className="relative z-10 flex h-full flex-col overflow-y-hidden">
      <div className="absolute inset-s-0 top-0 z-20 size-full bg-dataset-chunk-list-mask-bg" />
      {Array.from({ length: 10 }).map((_, index) => {
        return (
          <div key={index} className="flex items-start gap-x-2">
            <CheckboxSkeleton key={`${index}-checkbox`} className="mt-3.5 shrink-0" />
            <div className="grow">
              <CardSkelton />
              {index !== 9 && (
                <div className="w-full px-3">
                  <Separator
                    decorative
                    orientation="horizontal"
                    className="my-1 h-[0.5px] bg-divider-subtle"
                  />
                </div>
              )}
            </div>
          </div>
        )
      })}
    </div>
  )
}

export default React.memo(ParagraphListSkeleton)
