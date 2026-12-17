'use client'

import type { RecentAppResponse } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import Link from '@/next/link'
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

type ContinueWorkItemProps = {
  app: RecentAppResponse
  // TODO(subscription-downgrade-preview): Remove the preview-only card override after API integration.
  previewLockDialog?: DialogHandle
}

export function ContinueWorkItem({ app, previewLockDialog }: ContinueWorkItemProps) {
  const { t } = useTranslation(['app', 'explore'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const appNameId = useId()
  const appModeId = useId()
  const appMetadataId = useId()
  const [isPrefetchEnabled, setIsPrefetchEnabled] = useState(false)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const updatedAt = app.updated_at * 1000
  const appModeLabel = t(($) => $[appModeLabelKeys[app.mode]], { ns: 'app' })
  const isPreviewOnly = hasOnlyAppPreviewPermission(app.permission_keys)
  const isLockedForPreview = previewLockDialog !== undefined
  const href = getRedirectionPath(app, {
    currentUserId,
    resourceMaintainer: app.maintainer,
    workspacePermissionKeys,
    isRbacEnabled,
  })
  const cardClassName = cn(
    'relative flex min-w-0 items-center gap-3 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg px-4 pt-4 pb-4 text-start shadow-xs shadow-shadow-shadow-3',
    isPreviewOnly && !isLockedForPreview && 'cursor-not-allowed opacity-60',
  )

  const showPreviewOnlyAccessWarning = () => {
    toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
  }

  const intentHandlers = usePrefetchOnIntent({
    enabled: !isPreviewOnly && !isLockedForPreview && Boolean(app.id),
    onPrefetch: (prefetch) => {
      prefetch(
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: app.id } },
        }),
      )
    },
  })

  const cardContent = (
    <>
      <div className={cn('relative shrink-0', isLockedForPreview && 'opacity-60')}>
        <AppIcon size="large" icon={app} />
        <AppTypeIcon
          type={app.mode}
          wrapperClassName="absolute -right-0.5 -bottom-0.5 size-4 rounded-sm border-components-panel-on-panel-item-bg shadow-xs shadow-shadow-shadow-3"
          className="size-3"
        />
      </div>
      <div className={cn('min-w-0 py-px', isLockedForPreview && 'pe-6 opacity-60')}>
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

  if (isPreviewOnly || isLockedForPreview) {
    const unavailableButton = (
      <button
        type="button"
        aria-labelledby={`${appNameId} ${appModeId}`}
        aria-describedby={appMetadataId}
        className={cn(
          'absolute inset-0 z-10 touch-manipulation appearance-none rounded-xl border-0 bg-transparent p-0 outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
          !isLockedForPreview && 'cursor-not-allowed',
        )}
        onClick={isLockedForPreview ? undefined : showPreviewOnlyAccessWarning}
      />
    )
    return (
      <div className={cardClassName}>
        {previewLockDialog ? (
          <DialogTrigger handle={previewLockDialog} render={unavailableButton} />
        ) : (
          unavailableButton
        )}
        {cardContent}
        {isLockedForPreview && (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-e-4 top-5 i-ri-lock-line size-4 text-text-tertiary"
          />
        )}
      </div>
    )
  }

  return (
    <div className={cardClassName}>
      <Link
        href={href}
        prefetch={isPrefetchEnabled ? null : false}
        onMouseEnter={() => setIsPrefetchEnabled(true)}
        onPointerEnter={intentHandlers.onPointerEnter}
        onPointerLeave={intentHandlers.onPointerLeave}
        onFocus={(event) => {
          setIsPrefetchEnabled(true)
          intentHandlers.onFocus(event)
        }}
        onBlur={intentHandlers.onBlur}
        aria-labelledby={`${appNameId} ${appModeId}`}
        aria-describedby={appMetadataId}
        className="absolute inset-0 z-10 touch-manipulation rounded-xl outline-hidden focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      />
      {cardContent}
    </div>
  )
}
