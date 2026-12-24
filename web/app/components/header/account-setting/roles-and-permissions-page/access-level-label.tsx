import type { RbacResourceType } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ResourceAccess } from './access-levels'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { ACCESS_LEVELS, getAccessLevelNameKey } from './access-levels'

export function AccessLevelLabel({
  access: { level, extraKeys },
  resourceType,
  className,
}: {
  access: ResourceAccess
  resourceType: RbacResourceType
  className?: string
}) {
  const { t } = useTranslation(['permission'])
  const isCustom = !level && extraKeys.length > 0
  const reached = level ? ACCESS_LEVELS.indexOf(level) : -1

  return (
    <span className={cn('inline-flex min-w-0 items-center gap-2', className)}>
      {isCustom ? (
        <span aria-hidden className="i-ri-equalizer-2-line size-3.5 shrink-0 text-text-accent" />
      ) : (
        <span aria-hidden className="flex h-3 w-3.5 shrink-0 items-end gap-0.5">
          {ACCESS_LEVELS.map((item, index) => (
            <span
              key={item}
              className={cn(
                'w-0.75 rounded-[1px]',
                item === 'view' && 'h-1.5',
                item === 'edit' && 'h-2.25',
                item === 'full' && 'h-3',
                index <= reached ? 'bg-state-accent-solid' : 'bg-divider-deep',
              )}
            />
          ))}
        </span>
      )}
      <span className="truncate">
        {t(($) => $[isCustom ? 'level.custom' : getAccessLevelNameKey(resourceType, level)])}
      </span>
      {extraKeys.length > 0 && (
        <span className="shrink-0 text-text-tertiary tabular-nums">+{extraKeys.length}</span>
      )}
    </span>
  )
}
