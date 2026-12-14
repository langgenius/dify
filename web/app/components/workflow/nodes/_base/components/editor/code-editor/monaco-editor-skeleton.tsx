'use client'
import { SkeletonContainer, SkeletonRectangle } from '@/app/components/base/skeleton'

export function MonacoEditorSkeleton() {
  return (
    <SkeletonContainer
      aria-busy="true"
      data-testid="monaco-editor-loading"
      className="h-full w-full flex-1 animate-pulse overflow-hidden rounded-lg bg-components-input-bg-normal p-2 motion-reduce:animate-none"
    >
      <SkeletonRectangle className="my-0 h-3 w-3/5" />
      <SkeletonRectangle className="my-0 h-3 w-4/5" />
      <SkeletonRectangle className="my-0 h-3 w-2/5" />
    </SkeletonContainer>
  )
}
