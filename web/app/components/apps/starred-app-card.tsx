'use client'

import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { AppListDialogHandles } from './app-list-dialogs'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import {
  ResourceCard,
  ResourceCardButton,
  ResourceCardHeader,
  ResourceCardHeading,
  ResourceCardLink,
  ResourceCardTitle,
} from '@/app/components/base/resource-card'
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
    const showPreviewOnlyAccessWarning = useCallback(() => {
      toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
    }, [t])
    const intentHandlers = usePrefetchOnIntent({
      href,
      enabled: !isPreviewOnly && !isLocked && Boolean(app.id),
      getQueries: () => [
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: app.id } },
        }),
      ],
    })
    const entryContent = (
      <ResourceCardHeader
        className={cn(
          'py-4',
          isLocked && 'pe-10',
          showsAppPublishStatus(app) &&
            (!isPreviewOnly || isLocked) &&
            '[@media(hover:none)]:pe-22',
        )}
      >
        <div className="relative shrink-0">
          <AppIcon size="large" icon={app} />
          <AppTypeIcon
            type={app.mode}
            wrapperClassName="absolute -inset-e-0.5 -bottom-0.5 h-4 w-4 shadow-sm"
            className="size-3"
          />
        </div>
        <ResourceCardHeading>
          <ResourceCardTitle render={<h3>{app.name}</h3>} />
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
        </ResourceCardHeading>
      </ResourceCardHeader>
    )

    return (
      <ResourceCard
        ref={itemRef}
        interactive={!isPreviewOnly && !isLocked}
        dimmed={isLocked}
        className="h-18"
      >
        {isPreviewOnly && !isLocked ? (
          <>
            <ResourceCardButton
              data-step-by-step-tour-target={stepByStepTourCardTarget}
              data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
              className="cursor-not-allowed bg-background-section-burn"
              onClick={showPreviewOnlyAccessWarning}
            >
              {entryContent}
            </ResourceCardButton>
            <AppPublishStatus app={app} />
          </>
        ) : (
          <AppCardInteractions
            app={app}
            dialogs={dialogs}
            onDelete={() => onDelete(itemRef.current)}
          >
            {isLocked ? (
              <DialogTrigger
                handle={planLockDialog}
                render={<ResourceCardButton />}
                data-step-by-step-tour-target={stepByStepTourCardTarget}
                data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
              >
                {entryContent}
              </DialogTrigger>
            ) : (
              <ResourceCardLink
                render={<StudioListLink href={href} />}
                data-step-by-step-tour-target={stepByStepTourCardTarget}
                data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
                {...intentHandlers}
              >
                {entryContent}
              </ResourceCardLink>
            )}
          </AppCardInteractions>
        )}
        {isLocked && (
          <span
            aria-hidden
            className={cn(
              'pointer-events-none absolute inset-e-3 bottom-3 i-ri-lock-line size-4 text-text-tertiary',
              showsAppPublishStatus(app) && '[@media(hover:none)]:inset-e-13',
            )}
          />
        )}
      </ResourceCard>
    )
  },
)
