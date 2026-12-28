import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { ResourceCardSkeleton } from '@/app/components/base/resource-card'
import { RESOURCE_CARD_GRID_CLASS_NAME } from '@/app/components/base/resource-card/grid'

export function AgentRosterSkeleton({ className }: { className?: string }) {
  const { t } = useTranslation(['common'])

  return (
    <div
      role="status"
      aria-label={t(($) => $.loading)}
      className={cn('gap-2.5', RESOURCE_CARD_GRID_CLASS_NAME, className)}
    >
      <ResourceCardSkeleton media="avatar" subtitle />
    </div>
  )
}
