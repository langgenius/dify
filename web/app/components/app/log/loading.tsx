import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'

export function ConversationSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading, { ns: 'common' })}
      className="m-1 flex flex-1 flex-col gap-6 rounded-xl bg-background-section-burn px-3 pt-9 pb-4"
    >
      <Skeleton className="h-10 w-2/3 self-end rounded-xl" />
      <div className="flex flex-col gap-3 rounded-xl bg-components-panel-bg p-4">
        <SkeletonText className="w-1/3 body-md-regular" />
        <SkeletonText className="body-md-regular" />
        <SkeletonText className="w-4/5 body-md-regular" />
        <SkeletonText className="w-3/5 body-md-regular" />
      </div>
    </div>
  )
}
