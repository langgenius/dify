'use client'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'

type MonacoEditorSkeletonProps = {
  isEmpty: boolean
}

export function MonacoEditorSkeleton({ isEmpty }: MonacoEditorSkeletonProps) {
  return (
    <div
      aria-busy="true"
      data-testid="monaco-editor-loading"
      className="size-full flex-1 overflow-hidden rounded-lg bg-components-input-bg-normal ps-9 text-[13px] leading-4.5"
    >
      {!isEmpty && (
        <>
          <SkeletonText className="w-3/5" />
          <SkeletonText className="w-4/5" />
          <SkeletonText className="w-2/5" />
        </>
      )}
    </div>
  )
}
