import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ComponentProps } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useAtomValue } from 'jotai'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import { toast } from '@/app/notifications'
import { permissionContextAtom } from '@/context/permission-state'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'
import { hasOnlyAppPreviewPermission } from '@/utils/permission'

const appModeLabelKeys = {
  'advanced-chat': 'types.advanced',
  'agent-chat': 'types.agent',
  chat: 'types.chatbot',
  completion: 'types.completion',
  workflow: 'types.workflow',
} as const satisfies Record<RecentAppResponse['mode'], string>

function ContinueWorkCard({ className, ...props }: ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'relative isolate flex min-w-0 items-center gap-3 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg px-4 pt-4 pb-4 text-start shadow-xs shadow-shadow-shadow-3',
        className,
      )}
      {...props}
    />
  )
}

export function ContinueWorkItemSkeleton() {
  return (
    <ContinueWorkCard>
      <Skeleton className="size-10 rounded-[10px]" />
      <div className="min-w-0 flex-1 py-px">
        <SkeletonText className="w-2/3 system-md-semibold" />
        <SkeletonText className="w-1/2 system-xs-regular" />
      </div>
    </ContinueWorkCard>
  )
}

type ContinueWorkItemProps = {
  app: RecentAppResponse
  planLockDialog?: DialogHandle
}

export function ContinueWorkItem({ app, planLockDialog }: ContinueWorkItemProps) {
  const { t } = useTranslation(['app', 'explore'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const permissionContext = useAtomValue(permissionContextAtom)
  const appNameId = useId()
  const appModeId = useId()
  const appMetadataId = useId()
  const updatedAt = app.updated_at * 1000
  const appModeLabel = t(($) => $[appModeLabelKeys[app.mode]], { ns: 'app' })
  const isPreviewOnly = hasOnlyAppPreviewPermission(app.permission_keys)
  const isLocked = app.status === 'disabled'
  const href = getRedirectionPath(app, permissionContext)

  const showPreviewOnlyAccessWarning = () => {
    toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
  }

  const intentHandlers = usePrefetchOnIntent({
    href,
    enabled: !isPreviewOnly && !isLocked && Boolean(app.id),
    getQueries: () => [
      consoleQuery.apps.byAppId.get.queryOptions({
        input: { params: { app_id: app.id } },
      }),
    ],
  })

  const cardContent = (
    <>
      <div className={cn('relative shrink-0', isLocked && 'opacity-60')}>
        <AppIcon size="large" icon={app} />
        <AppTypeIcon
          type={app.mode}
          wrapperClassName="absolute -inset-e-0.5 -bottom-0.5 size-4 rounded-sm border-components-panel-on-panel-item-bg shadow-xs shadow-shadow-shadow-3"
          className="size-3"
        />
      </div>
      <div className={cn('min-w-0 py-px', isLocked && 'pe-6 opacity-60')}>
        <h3 id={appNameId} className="truncate system-md-semibold text-text-secondary">
          {app.name}
        </h3>
        <span id={appModeId} className="sr-only">
          {appModeLabel}
        </span>
        <div
          id={appMetadataId}
          className="flex min-w-0 items-center gap-1 system-xs-regular text-text-tertiary"
        >
          {app.author_name && (
            <>
              <span className="min-w-0 truncate">{app.author_name}</span>
              <span className="shrink-0" aria-hidden="true">
                ·
              </span>
            </>
          )}
          <span className="min-w-0 truncate">
            {t(($) => $['continueWork.editedAt'], {
              ns: 'explore',
              time: formatTimeFromNow(updatedAt),
            })}
          </span>
        </div>
      </div>
    </>
  )

  if (isPreviewOnly || isLocked) {
    const unavailableButton = (
      <button
        type="button"
        aria-labelledby={`${appNameId} ${appModeId}`}
        aria-describedby={appMetadataId}
        className={cn(
          'absolute inset-0 z-10 touch-manipulation appearance-none rounded-xl border-0 bg-transparent p-0 outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          !isLocked && 'cursor-not-allowed',
        )}
        onClick={isLocked ? undefined : showPreviewOnlyAccessWarning}
      />
    )
    return (
      <ContinueWorkCard className={!isLocked ? 'cursor-not-allowed opacity-60' : undefined}>
        {isLocked ? (
          <DialogTrigger handle={planLockDialog} render={unavailableButton} />
        ) : (
          unavailableButton
        )}
        {cardContent}
        {isLocked && (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-e-4 top-5 i-ri-lock-line size-4 text-text-tertiary"
          />
        )}
      </ContinueWorkCard>
    )
  }

  return (
    <ContinueWorkCard>
      <Link
        to={href}
        onPointerEnter={intentHandlers.onPointerEnter}
        onPointerLeave={intentHandlers.onPointerLeave}
        onFocus={intentHandlers.onFocus}
        onBlur={intentHandlers.onBlur}
        aria-labelledby={`${appNameId} ${appModeId}`}
        aria-describedby={appMetadataId}
        className="absolute inset-0 z-10 touch-manipulation rounded-xl outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      />
      {cardContent}
    </ContinueWorkCard>
  )
}
