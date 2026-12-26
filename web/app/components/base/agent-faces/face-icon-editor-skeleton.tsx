import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'

export function FaceIconEditorSkeleton() {
  return (
    <div aria-hidden="true" className="flex min-h-0 flex-1 flex-col">
      <div className="grid min-h-0 flex-1 grid-cols-4 content-start justify-items-center gap-1 overflow-hidden px-3 py-1.5">
        {Array.from({ length: 20 }, (_, index) => (
          <div key={index} className="flex size-13 items-center justify-center">
            <Skeleton className="size-11 rounded-full" />
          </div>
        ))}
      </div>
      <div className="shrink-0 border-t border-divider-subtle bg-components-panel-bg-blur px-3 pt-2 pb-2.5 backdrop-blur-sm">
        <div className="px-0.5 py-1">
          <SkeletonText className="w-20" />
        </div>
        <div className="grid grid-cols-8 justify-items-center gap-1 pt-0.5">
          {Array.from({ length: 8 }, (_, index) => (
            <div key={index} className="flex size-8 items-center justify-center">
              <Skeleton className="size-6 rounded-full" />
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
