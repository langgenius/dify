'use client'

import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { AppListDialogHandles } from './app-list-dialogs'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'
import { hasOnlyAppPreviewPermission } from '@/utils/permission'
import { formatTime } from '@/utils/time'
import { AppCardInteractions } from './app-card/interactions'
import { AppPublishStatus } from './app-publish-status'
import { showsAppPublishStatus } from './app-type'
import { StudioListLink } from './list-navigation'

type StarredAppCardProps = {
  app: AppPartial
  planLockDialog?: DialogHandle
  dialogs: AppListDialogHandles
  onDelete: (item: HTMLLIElement | null) => void
  stepByStepTourCardTarget?: string
  stepByStepTourCardHighlightPart?: string
}

export const StarredAppCard = memo(
  ({
    app,
    planLockDialog,
    dialogs,
    onDelete,
    stepByStepTourCardTarget,
    stepByStepTourCardHighlightPart,
  }: StarredAppCardProps) => {
    const itemRef = useRef<HTMLLIElement>(null)
    const { t } = useTranslation(['app', 'common', 'time'])
    const { data: currentUserId } = useSuspenseQuery({
      ...userProfileQueryOptions(),
      select: (data) => data.profile.id,
    })
    const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
    const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
    const isRbacEnabled = systemFeatures.rbac_enabled
    const isPreviewOnly = hasOnlyAppPreviewPermission(app.permission_keys)
    const isLocked = app.status === 'disabled'

    const editTimeText = useMemo(() => {
      const timestamp = app.updated_at || app.created_at
      if (!timestamp) return ''

      const timeText = formatTime({
        date: timestamp * 1000,
        dateFormat: `${t(($) => $['dateFormats.compact'], { ns: 'time' })}`,
      })
      return `${t(($) => $.editedAt, { ns: 'common' })} ${timeText}`
    }, [app.created_at, app.updated_at, t])
    const href = getRedirectionPath(app, {
      currentUserId,
      resourceMaintainer: app.maintainer,
      workspacePermissionKeys,
      isRbacEnabled,
    })
    const cardClassName = 'flex h-18 w-full min-w-0 items-center gap-3 rounded-xl px-4 py-3'
    const showPreviewOnlyAccessWarning = useCallback(() => {
      toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
    }, [t])
    const intentHandlers = usePrefetchOnIntent({
      enabled: !isPreviewOnly && !isLocked && Boolean(app.id),
      onPrefetch: (prefetch) => {
        prefetch(
          consoleQuery.apps.byAppId.get.queryOptions({
            input: { params: { app_id: app.id } },
          }),
        )
      },
    })
    const appNameId = useId()
    const publishStatusId = showsAppPublishStatus(app) ? `${appNameId}-publish-status` : undefined
    const cardContent = (
      <>
        <div className="relative shrink-0">
          <AppIcon size="large" icon={app} />
          <AppTypeIcon
            type={app.mode}
            wrapperClassName="absolute -right-0.5 -bottom-0.5 h-4 w-4 shadow-sm"
            className="size-3"
          />
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5 py-px">
          <div id={appNameId} className="truncate system-md-semibold text-text-secondary">
            {app.name}
          </div>
          <div className="flex min-w-0 items-center gap-1 system-xs-regular text-text-tertiary">
            {app.author_name && (
              <span
                className={cn(
                  'max-w-full shrink-0 truncate',
                  editTimeText && '[@media(hover:none)]:max-w-1/2',
                )}
              >
                {app.author_name}
              </span>
            )}
            {app.author_name && editTimeText && <span className="shrink-0">·</span>}
            {editTimeText && <span className="min-w-0 truncate">{editTimeText}</span>}
          </div>
        </div>
      </>
    )

    return (
      <li
        ref={itemRef}
        className={cn(
          "group relative isolate overflow-hidden rounded-xl border-[0.5px] border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3 transition-shadow duration-200 after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-xl after:content-[''] focus-within:bg-components-card-bg-alt has-[>a:focus-visible]:after:outline-2 has-[>a:focus-visible]:after:-outline-offset-2 has-[>a:focus-visible]:after:outline-state-accent-solid has-[>a:focus-visible]:after:outline-solid has-[>button:focus-visible]:after:outline-2 has-[>button:focus-visible]:after:-outline-offset-2 has-[>button:focus-visible]:after:outline-state-accent-solid has-[>button:focus-visible]:after:outline-solid motion-reduce:transition-none",
          !isPreviewOnly &&
            !isLocked &&
            'hover:bg-components-card-bg-alt hover:shadow-md hover:shadow-shadow-shadow-5 has-data-popup-open:bg-components-card-bg-alt has-data-popup-open:shadow-md has-data-popup-open:shadow-shadow-shadow-5 [@media(hover:none)]:bg-components-card-bg-alt',
        )}
      >
        {publishStatusId && <AppPublishStatus id={publishStatusId} />}
        {isLocked ? (
          <AppCardInteractions
            app={app}
            dialogs={dialogs}
            onDelete={() => onDelete(itemRef.current)}
          >
            <DialogTrigger
              handle={planLockDialog}
              aria-labelledby={appNameId}
              aria-describedby={publishStatusId}
              className={cn(
                cardClassName,
                'pe-10 text-start opacity-60 focus-visible:-outline-offset-2',
                publishStatusId && '[@media(hover:none)]:pe-22',
              )}
            >
              {cardContent}
            </DialogTrigger>
          </AppCardInteractions>
        ) : isPreviewOnly ? (
          <button
            type="button"
            aria-labelledby={appNameId}
            aria-describedby={publishStatusId}
            data-step-by-step-tour-target={stepByStepTourCardTarget}
            data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
            className={cn(
              cardClassName,
              'cursor-not-allowed bg-background-section-burn text-start outline-hidden',
            )}
            onClick={showPreviewOnlyAccessWarning}
          >
            {cardContent}
          </button>
        ) : (
          <AppCardInteractions
            app={app}
            dialogs={dialogs}
            onDelete={() => onDelete(itemRef.current)}
          >
            <StudioListLink
              href={href}
              aria-labelledby={appNameId}
              aria-describedby={publishStatusId}
              data-step-by-step-tour-target={stepByStepTourCardTarget}
              data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
              className={cn(
                cardClassName,
                'outline-hidden',
                publishStatusId && '[@media(hover:none)]:pe-22',
              )}
              {...intentHandlers}
            >
              {cardContent}
            </StudioListLink>
          </AppCardInteractions>
        )}
        {isLocked && (
          <span
            aria-hidden
            className={cn(
              'pointer-events-none absolute inset-e-3 bottom-3 i-ri-lock-line size-4 text-text-tertiary',
              publishStatusId && '[@media(hover:none)]:inset-e-13',
            )}
          />
        )}
      </li>
    )
  },
)
