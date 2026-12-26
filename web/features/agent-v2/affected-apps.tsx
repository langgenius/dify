import type { ReactNode } from 'react'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import AppIcon from '@/app/components/base/app-icon'
import { getReferencedAppPath } from './agent-references'

export type AffectedApp = {
  id: string
  name: string
  icon: AppIconProps['icon']
  agentId?: string | null
}

const unknownCountRows = 3

/**
 * The apps that lose an agent when it is deleted or disabled. The area takes its final height on
 * the first render: from the apps, from `count`, or a fixed one when neither is known.
 */
export function AffectedApps({
  apps,
  count,
  title,
  isError,
  isRetrying,
  onRetry,
  className,
}: {
  apps?: readonly AffectedApp[]
  count?: number | null
  title: (count: number) => ReactNode
  isError: boolean
  isRetrying: boolean
  onRetry: () => void
  className?: string
}) {
  const { t } = useTranslation(['agentRoster', 'app'])
  const knownCount = apps?.length ?? count
  const [hasFixedHeight] = useState(knownCount == null)
  const rowCount = knownCount ?? unknownCountRows
  const hasList = hasFixedHeight || rowCount > 0
  const showsErrorInList = isError && !apps && hasList
  const showsEmptyInList = hasFixedHeight && knownCount === 0

  return (
    <section className={cn('flex flex-col gap-1', className)}>
      <div className="flex h-6 items-center gap-2 system-sm-medium text-text-secondary">
        {isError && !showsErrorInList ? (
          <AffectedAppsError isRetrying={isRetrying} onRetry={onRetry} />
        ) : (
          <h3 className="min-w-0 truncate">
            {knownCount == null || showsEmptyInList
              ? t(($) => $['external.overview.usedInApps'])
              : knownCount === 0
                ? t(($) => $['external.overview.emptyApps'])
                : title(knownCount)}
          </h3>
        )}
      </div>
      {hasList && (
        <ScrollArea
          className={cn(
            'overflow-hidden rounded-xl border border-divider-subtle bg-background-section',
            hasFixedHeight && 'h-26.5',
          )}
        >
          <ScrollAreaViewport className={cn(!hasFixedHeight && 'max-h-46.5')}>
            <ScrollAreaContent style={{ minWidth: 0 }} className="p-1">
              {showsErrorInList ? (
                <div
                  className="flex items-center justify-center gap-2 px-2 system-sm-regular text-text-secondary"
                  style={{ height: `${Math.min(rowCount, 5) * 2}rem` }}
                >
                  <AffectedAppsError isRetrying={isRetrying} onRetry={onRetry} />
                </div>
              ) : showsEmptyInList ? (
                <p className="flex h-24 items-center justify-center px-2 system-sm-regular text-text-tertiary">
                  {t(($) => $['external.overview.emptyApps'])}
                </p>
              ) : apps ? (
                <ul>
                  {apps.map((app) => (
                    <li key={app.id}>
                      <Link
                        to={getReferencedAppPath(app.id, app.agentId)}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="group/app flex h-8 items-center gap-2 rounded-lg ps-1 pe-2 outline-hidden hover:bg-state-base-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
                      >
                        <AppIcon size="tiny" icon={app.icon} className="shrink-0" />
                        <span className="min-w-0 truncate system-sm-medium text-text-primary">
                          {app.name}
                        </span>
                        {app.agentId && (
                          <span className="shrink-0 system-xs-regular text-text-tertiary">
                            {t(($) => $['types.agent'], { ns: 'app' })}
                          </span>
                        )}
                        <span
                          aria-hidden
                          className="ms-auto i-ri-external-link-line size-3.5 shrink-0 text-text-quaternary group-hover/app:text-text-secondary group-focus-visible/app:text-text-secondary [&:dir(rtl)]:-scale-x-100"
                        />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                Array.from({ length: rowCount }, (_, index) => (
                  <div key={index} className="flex h-8 items-center gap-2 ps-1 pe-2">
                    <Skeleton className="size-6 rounded-md" />
                    <SkeletonText className={cn('system-sm-medium', index % 2 ? 'w-24' : 'w-36')} />
                  </div>
                ))
              )}
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar>
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>
      )}
    </section>
  )
}

function AffectedAppsError({ isRetrying, onRetry }: { isRetrying: boolean; onRetry: () => void }) {
  const { t } = useTranslation(['agentRoster', 'common'])

  return (
    <div role="alert" className="flex min-w-0 flex-1 items-center gap-1.5">
      <span aria-hidden className="i-ri-error-warning-fill size-4 shrink-0 text-text-destructive" />
      <span className="min-w-0 truncate">{t(($) => $['affectedApps.loadFailed'])}</span>
      <Button
        type="button"
        variant="secondary"
        size="sm"
        className="ms-auto shrink-0"
        loading={isRetrying}
        onClick={onRetry}
      >
        {t(($) => $['operation.retry'], { ns: 'common' })}
      </Button>
    </div>
  )
}
