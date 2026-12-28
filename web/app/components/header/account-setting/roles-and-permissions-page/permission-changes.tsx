import type { PermissionChange } from './permission-diff'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { getPermissionName } from './permission-text'

const VISIBLE_CHANGES = 3

/** Reviews unsaved permission changes next to the action that saves them. */
export function PermissionChanges({
  changes,
  impact,
  isSummary,
}: {
  changes: PermissionChange[]
  impact?: string
  /** Leaves out the names, to make room for something more urgent. */
  isSummary: boolean
}) {
  const { t } = useTranslation(['permission', 'permissionDescriptions', 'permissionKeys'])
  const hiddenCount = changes.length - VISIBLE_CHANGES

  return (
    <div>
      <p className="system-xs-semibold text-text-secondary">
        {t(($) => $['changes.count'], { count: changes.length })}
        {impact && <span className="system-xs-regular text-text-tertiary"> · {impact}</span>}
      </p>
      {!isSummary && (
        <ul className="mt-0.5 flex flex-wrap gap-x-3 system-xs-regular text-text-tertiary">
          {changes.slice(0, VISIBLE_CHANGES).map(({ key, added }) => (
            <li key={key} className="flex min-w-0 items-center gap-1">
              <span
                role="img"
                aria-label={added ? t(($) => $['changes.added']) : t(($) => $['changes.removed'])}
                className={cn(
                  'size-3 shrink-0',
                  added
                    ? 'i-ri-add-line text-text-success'
                    : 'i-ri-subtract-line text-text-destructive',
                )}
              />
              <span className="truncate">{getPermissionName(t, key)}</span>
            </li>
          ))}
          {hiddenCount > 0 && <li className="tabular-nums">+{hiddenCount}</li>}
        </ul>
      )}
    </div>
  )
}
