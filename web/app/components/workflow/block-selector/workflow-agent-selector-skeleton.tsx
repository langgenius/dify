import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'

export function WorkflowAgentSelectorSkeleton() {
  const { t } = useTranslation(['common'])
  return (
    <div role="status" aria-label={t(($) => $.loading)}>
      {Array.from({ length: 3 }, (_, index) => (
        <div key={index} className="flex items-center gap-2 py-1.5 ps-3 pe-2">
          <Skeleton className="size-8 rounded-lg" />
          <div className="flex min-w-0 flex-1 flex-col">
            <SkeletonText className="w-32 system-sm-medium" />
            <SkeletonText className="w-48 system-xs-regular" />
          </div>
        </div>
      ))}
    </div>
  )
}
