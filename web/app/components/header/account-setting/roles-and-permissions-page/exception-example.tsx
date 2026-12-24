import { useTranslation } from 'react-i18next'
import { AccessLevelLabel } from './access-level-label'

/** Explains permission sets with one member who has more access to a single app. */
export function ExceptionExample() {
  const { t } = useTranslation(['permission'])

  return (
    <figure className="grid gap-4 rounded-xl bg-background-section-burn p-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] sm:items-center">
      <figcaption>
        <p className="system-sm-semibold text-text-primary">
          {t(($) => $['permissionSet.intro.title'])}
        </p>
        <p className="mt-1 system-xs-regular text-text-tertiary">
          {t(($) => $['permissionSet.intro.description'])}
        </p>
      </figcaption>
      <dl className="min-w-0 overflow-hidden rounded-lg border border-components-panel-border bg-components-panel-on-panel-item-bg system-xs-regular shadow-xs">
        <div className="flex items-center justify-between gap-3 px-3 py-2">
          <dt className="min-w-0 truncate text-text-tertiary">
            {t(($) => $['permissionSet.intro.otherApps'])}
          </dt>
          <dd className="shrink-0 text-text-secondary">
            <AccessLevelLabel access={{ level: 'view', extraKeys: [] }} resourceType="app" />
          </dd>
        </div>
        <div className="flex items-center justify-between gap-3 border-t border-divider-subtle bg-state-accent-hover px-3 py-2">
          <dt className="min-w-0 truncate text-text-secondary">
            {t(($) => $['permissionSet.intro.oneApp'])}
          </dt>
          <dd className="shrink-0 text-text-primary">
            <AccessLevelLabel access={{ level: 'edit', extraKeys: [] }} resourceType="app" />
          </dd>
        </div>
      </dl>
    </figure>
  )
}
