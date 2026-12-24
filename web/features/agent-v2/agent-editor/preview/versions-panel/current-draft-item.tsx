import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useTranslation } from 'react-i18next'
import { VersionTimelineDot } from './version-timeline-dot'

export function CurrentDraftItemSkeleton() {
  return (
    <div className="flex w-full items-start gap-1 py-1 ps-2 pe-1.5">
      <VersionTimelineDot isActive={false} isFirst isLast={false} />
      <div className="min-w-0 flex-1 py-1">
        <SkeletonText className="w-24 system-sm-semibold" />
      </div>
    </div>
  )
}

export function CurrentDraftItem({
  isActive,
  isLast,
  onSelect,
}: {
  isActive: boolean
  isLast: boolean
  onSelect: () => void
}) {
  const { t: tWorkflow } = useTranslation(['workflowHistory'])

  return (
    <button
      type="button"
      aria-current={isActive ? 'true' : undefined}
      onClick={onSelect}
      className={cn(
        'flex w-full items-start gap-1 rounded-lg py-1 ps-2 pe-1.5 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        isActive ? 'bg-state-accent-active' : 'hover:bg-state-base-hover',
      )}
    >
      <VersionTimelineDot isActive={isActive} isFirst isLast={isLast} />
      <div className="min-w-0 flex-1 py-1">
        <p
          className={cn(
            'truncate system-sm-semibold',
            isActive ? 'text-text-accent' : 'text-text-secondary',
          )}
        >
          {tWorkflow(($) => $['versionHistory.currentDraft'], { ns: 'workflowHistory' })}
        </p>
      </div>
    </button>
  )
}
