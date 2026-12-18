'use client'

import type { InstalledAppResponse } from '@dify/contracts/api/console/installed-apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMutation } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import AppCardSummary from '@/app/components/app/app-card-summary'
import { consoleQuery } from '@/service/console'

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
        <div className={isLocked ? 'opacity-60' : undefined}>
          <AppCardSummary app={app.app} />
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
          {pin.error.message}
        </p>
      )}
    </li>
  )
}
