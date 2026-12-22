import { DialogBody, DialogFooter } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'

export function SystemModelFieldsSkeleton() {
  const { t } = useTranslation(['common'])
  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="flex flex-col gap-4"
    >
      {Array.from({ length: 5 }, (_, index) => (
        <div key={index} className="flex flex-col gap-1">
          <div className="flex h-6 items-center">
            <SkeletonRectangle className="w-32" />
          </div>
          <SkeletonRectangle className="my-0 h-8 rounded-lg" />
        </div>
      ))}
    </div>
  )
}

export function SystemModelLoading() {
  return (
    <>
      <DialogBody>
        <SystemModelFieldsSkeleton />
      </DialogBody>
      <DialogFooter>
        <SkeletonRectangle className="my-0 h-8 w-18 rounded-lg" />
        <SkeletonRectangle className="my-0 h-8 w-18 rounded-lg" />
      </DialogFooter>
    </>
  )
}
