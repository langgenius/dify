import { Button } from '@langgenius/dify-ui/button'
import { DialogBody, DialogClose, DialogFooter } from '@langgenius/dify-ui/dialog'
import { useTranslation } from 'react-i18next'
import { SkeletonRectangle } from '@/app/components/base/skeleton'

export function SystemModelFieldsSkeleton() {
  const { t } = useTranslation(['common'], { useSuspense: false })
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
  const { t, ready } = useTranslation(['common'], { useSuspense: false })

  return (
    <>
      <DialogBody>
        <SystemModelFieldsSkeleton />
      </DialogBody>
      <DialogFooter>
        {ready ? (
          <>
            <DialogClose render={<Button className="min-w-18" />}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </DialogClose>
            <Button className="min-w-18" variant="primary" disabled>
              {t(($) => $['operation.save'], { ns: 'common' })}
            </Button>
          </>
        ) : (
          <>
            <SkeletonRectangle className="my-0 h-8 w-18 rounded-lg" />
            <SkeletonRectangle className="my-0 h-8 w-18 rounded-lg" />
          </>
        )}
      </DialogFooter>
    </>
  )
}
