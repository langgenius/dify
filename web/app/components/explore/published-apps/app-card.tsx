import type { InstalledAppResponse } from '@dify/contracts/api/console/installed-apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon, AppTypeLabel } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'

type Props = {
  app: InstalledAppResponse
  dialog: DialogHandle<string>
  planLockDialog: DialogHandle
}

export default function PublishedAppCard({ app, dialog, planLockDialog }: Props) {
  const { t } = useTranslation(['app'])
  const isLocked = app.app.status === 'disabled'
  const lockStatusId = useId()
  const pin = useMutation(
    consoleQuery.installedApps.byInstalledAppId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const togglePin = () => {
    if (pin.isPending) return
    pin.mutate({
      params: { installed_app_id: app.id },
      body: { is_pinned: !app.is_pinned },
    })
  }

  return (
    <li
      className={cn(
        'group relative flex min-w-0 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pb-3 shadow-xs',
        !isLocked && 'hover:bg-components-panel-on-panel-item-bg-hover',
      )}
    >
      <DialogTrigger
        handle={isLocked ? planLockDialog : dialog}
        payload={isLocked ? undefined : app.id}
        aria-label={app.app.name}
        aria-describedby={isLocked ? lockStatusId : undefined}
        // oxlint-disable-next-line shadcn/no-restyle -- The stretched card overlay owns the inset focus outline around the full card.
        className="text-start after:absolute after:inset-0 after:rounded-xl focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-state-accent-solid focus-visible:after:outline-solid"
      >
        <div
          className={cn(
            'flex shrink-0 items-center gap-3 px-4 pt-4 pb-2',
            isLocked && 'opacity-60',
          )}
        >
          <div className="relative shrink-0">
            <AppIcon size="large" icon={app.app} />
            <AppTypeIcon
              type={app.app.mode}
              wrapperClassName="absolute -bottom-0.5 -end-0.5 size-4 shadow-sm"
              className="size-3"
            />
          </div>
          <div className="flex w-0 grow flex-col gap-1 py-px">
            <div className="truncate text-sm/5 font-semibold text-text-secondary">
              {app.app.name}
            </div>
            <div className="truncate system-2xs-medium-uppercase text-text-tertiary">
              <AppTypeLabel type={app.app.mode} />
            </div>
          </div>
        </div>
        <div
          className={cn(
            'shrink-0 px-4 py-1 system-xs-regular text-text-tertiary',
            isLocked && 'opacity-60',
          )}
        >
          <div className="line-clamp-2 min-h-8">{app.app.description}</div>
        </div>
      </DialogTrigger>
      <div className="mt-auto flex min-h-9.5 items-center justify-end gap-1 px-4 pt-2">
        {isLocked ? (
          <>
            <span
              aria-hidden
              className="pointer-events-none mx-1.5 i-ri-lock-line size-4 text-text-tertiary"
            />
            <span id={lockStatusId} className="sr-only">
              {t(($) => $['studio.planLocked.status'], { ns: 'app' })}
            </span>
          </>
        ) : (
          <IconButton
            size="md"
            className="relative size-7"
            disabled={pin.isPending}
            aria-pressed={app.is_pinned}
            aria-label={
              app.is_pinned
                ? t(($) => $['endUser.unstarApp'], { ns: 'app', name: app.app.name })
                : t(($) => $['endUser.starApp'], { ns: 'app', name: app.app.name })
            }
            onClick={togglePin}
          >
            <span
              aria-hidden
              className={cn(
                'size-4',
                pin.isPending
                  ? 'i-ri-loader-4-line animate-spin'
                  : app.is_pinned
                    ? 'i-ri-star-fill text-util-colors-yellow-yellow-500'
                    : 'i-ri-star-line',
              )}
            />
          </IconButton>
        )}
      </div>
      {!isLocked && pin.error && (
        <p role="alert" className="px-4 system-xs-regular text-text-destructive">
          {getErrorMessage(pin.error)}
        </p>
      )}
    </li>
  )
}

export function PublishedAppCardSkeleton() {
  return (
    <div className="flex min-w-0 flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg pb-3 shadow-xs">
      <div className="flex shrink-0 items-center gap-3 px-4 pt-4 pb-2">
        <Skeleton className="size-10 rounded-[10px]" />
        <div className="flex w-0 grow flex-col gap-1 py-px">
          <SkeletonText className="w-2/3 text-sm/5" />
          <SkeletonText className="w-1/3 system-2xs-medium" />
        </div>
      </div>
      <div className="shrink-0 px-4 py-1">
        <SkeletonText className="w-full system-xs-regular" />
        <SkeletonText className="w-4/5 system-xs-regular" />
      </div>
      <div className="flex min-h-9.5 items-center justify-end px-5.5 pt-2">
        <Skeleton className="size-4" />
      </div>
    </div>
  )
}
