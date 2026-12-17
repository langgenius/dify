'use client'

import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { AppListDialogHandles } from '../app-list-dialogs'
import type { WorkflowOnlineUser } from '@/models/app'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { uniqBy } from 'es-toolkit'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import AppCardSummary from '@/app/components/app/app-card-summary'
import { CardStatus } from '@/app/components/base/card-status'
import { CollaboratorAvatarStack } from '@/app/components/workflow/collaboration/components/collaborator-avatar'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { TagSelector } from '@/features/tag-management/tag-selector'
import { usePrefetchOnIntent } from '@/hooks/use-prefetch-on-intent'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'
import {
  getAppACLCapabilities,
  hasOnlyAppPreviewPermission,
  hasPermission,
} from '@/utils/permission'
import { formatTime } from '@/utils/time'
import { showsAppPublishStatus } from '../app-type'
import { StudioListLink } from '../list-navigation'
import { AppCardInteractions } from './interactions'

const EMPTY_ONLINE_USERS: WorkflowOnlineUser[] = []

type AppCardProps = {
  app: AppPartial
  // TODO(subscription-downgrade-preview): Remove the preview-only card override after API integration.
  previewLockDialog?: DialogHandle
  dialogs: AppListDialogHandles
  onDelete: (item: HTMLLIElement | null) => void
  onlineUsers?: WorkflowOnlineUser[]
  onOpenTagManagement?: () => void
  stepByStepTourActionMenuOpen?: boolean
  stepByStepTourCardTarget?: string
  stepByStepTourCardHighlightPart?: string
  stepByStepTourActionMenuHighlightPart?: string
}

export const AppCard = memo(
  ({
    app,
    previewLockDialog,
    dialogs,
    onDelete,
    onlineUsers = EMPTY_ONLINE_USERS,
    onOpenTagManagement,
    stepByStepTourActionMenuOpen = false,
    stepByStepTourCardTarget,
    stepByStepTourCardHighlightPart,
    stepByStepTourActionMenuHighlightPart,
  }: AppCardProps) => {
    const itemRef = useRef<HTMLLIElement>(null)
    const { t } = useTranslation(['app', 'common', 'time', 'workflow'])
    const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
    const { data: currentUserId } = useSuspenseQuery({
      ...userProfileQueryOptions(),
      select: (data) => data.profile.id,
    })
    const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
    const isRbacEnabled = systemFeatures.rbac_enabled
    const resourceMaintainer = app.maintainer ?? undefined
    const maintainerPermissionOptions = useMemo(
      () => ({
        currentUserId,
        resourceMaintainer,
        workspacePermissionKeys,
        isRbacEnabled,
      }),
      [currentUserId, isRbacEnabled, resourceMaintainer, workspacePermissionKeys],
    )
    const appACLCapabilities = useMemo(
      () => getAppACLCapabilities(app.permission_keys, maintainerPermissionOptions),
      [app.permission_keys, maintainerPermissionOptions],
    )
    const isPreviewOnly = hasOnlyAppPreviewPermission(app.permission_keys)
    const canManageAppTags = hasPermission(workspacePermissionKeys, 'app.tag.manage')
    const canBindOrUnbindTags = !isPreviewOnly && (canManageAppTags || appACLCapabilities.canEdit)
    const editTimeText = useMemo(() => {
      const timestamp = app.updated_at || app.created_at
      if (!timestamp) return ''

      const timeText = formatTime({
        date: timestamp * 1000,
        dateFormat: `${t(($) => $['dateFormats.compact'], { ns: 'time' })}`,
      })
      return `${t(($) => $.editedAt, { ns: 'common' })} ${timeText}`
    }, [app.updated_at, app.created_at, t])

    const appModeLabel = useMemo(() => {
      switch (app.mode) {
        case 'chat':
          return t(($) => $['types.chatbot'], { ns: 'app' })
        case 'advanced-chat':
          return t(($) => $['types.advanced'], { ns: 'app' })
        case 'agent-chat':
          return t(($) => $['types.agent'], { ns: 'app' })
        case 'completion':
          return t(($) => $['types.completion'], { ns: 'app' })
        case 'workflow':
          return app.workflow_kind === 'evaluation'
            ? t(($) => $['types.evaluationWorkflow'], { ns: 'app' })
            : t(($) => $['types.workflow'], { ns: 'app' })
        default:
          return app.mode
      }
    }, [app.mode, app.workflow_kind, t])

    const onlinePresenceUsers = useMemo(() => {
      return uniqBy(
        onlineUsers.map((user, index) => ({
          id: user.user_id || user.sid || `${app.id}-online-${index}`,
          name: user.username || user.user_id || user.sid || `${index + 1}`,
          avatarUrl: user.avatar || null,
        })),
        (user) => user.id,
      )
    }, [app.id, onlineUsers])
    const appNameId = useId()
    const appDescriptionId = useId()
    const publishStatusId = showsAppPublishStatus(app) ? `${appNameId}-publish-status` : undefined
    const describedBy =
      [publishStatusId, app.description && appDescriptionId].filter(Boolean).join(' ') || undefined

    const appHref = getRedirectionPath(app, maintainerPermissionOptions)
    const disabledForPreview = previewLockDialog !== undefined
    const isUnavailable = isPreviewOnly || disabledForPreview
    const appCardClassName = cn(
      'inline-flex h-full w-full touch-manipulation flex-col rounded-xl outline-hidden',
      disabledForPreview && 'opacity-60',
      isPreviewOnly && !disabledForPreview && 'cursor-not-allowed bg-background-section-burn',
    )
    const showPreviewOnlyAccessWarning = useCallback(() => {
      toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
    }, [t])
    const intentHandlers = usePrefetchOnIntent({
      enabled: !isUnavailable && Boolean(app.id),
      onPrefetch: (prefetch) => {
        prefetch(
          consoleQuery.apps.byAppId.get.queryOptions({
            input: { params: { app_id: app.id } },
          }),
        )
      },
    })
    const appCardContent = (
      <>
        <AppCardSummary
          app={app}
          nameId={appNameId}
          descriptionId={appDescriptionId}
          typeLabel={appModeLabel}
        >
          {onlinePresenceUsers.length > 0 && (
            <div className="ms-3 flex shrink-0 items-start">
              <CollaboratorAvatarStack
                collaborators={onlinePresenceUsers}
                size="xxs"
                maxVisible={3}
              />
            </div>
          )}
        </AppCardSummary>
        <div
          className={cn(
            'mt-auto flex min-w-0 shrink-0 items-center overflow-hidden ps-4 pe-4 pt-8.5 pb-3 system-xs-regular text-text-tertiary',
            disabledForPreview && 'pe-10',
          )}
        >
          <div className="flex min-w-0 flex-1 items-center gap-1 whitespace-nowrap">
            {app.author_name && (
              <>
                <div className="min-w-0 truncate">{app.author_name}</div>
                <div className="shrink-0">·</div>
              </>
            )}
            <div className="min-w-0 truncate">{editTimeText}</div>
          </div>
        </div>
      </>
    )

    const unavailableButton = (
      <button
        type="button"
        aria-labelledby={appNameId}
        aria-describedby={describedBy}
        data-step-by-step-tour-target={stepByStepTourCardTarget}
        data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
        className={cn(appCardClassName, 'text-start')}
        onClick={disabledForPreview ? undefined : showPreviewOnlyAccessWarning}
      >
        {appCardContent}
      </button>
    )

    return (
      <li
        ref={itemRef}
        className={cn(
          "group relative isolate col-span-1 min-h-41.5 min-w-0 overflow-hidden rounded-xl border-[0.5px] border-solid border-components-card-border bg-components-card-bg shadow-xs shadow-shadow-shadow-3 transition-shadow duration-200 ease-in-out after:pointer-events-none after:absolute after:inset-0 after:z-1 after:rounded-xl after:content-[''] focus-within:bg-components-card-bg-alt has-[>a:focus-visible]:after:outline-2 has-[>a:focus-visible]:after:-outline-offset-2 has-[>a:focus-visible]:after:outline-state-accent-solid has-[>a:focus-visible]:after:outline-solid has-[>button:focus-visible]:after:outline-2 has-[>button:focus-visible]:after:-outline-offset-2 has-[>button:focus-visible]:after:outline-state-accent-solid has-[>button:focus-visible]:after:outline-solid motion-reduce:transition-none",
          !isUnavailable &&
            'hover:bg-components-card-bg-alt hover:shadow-md hover:shadow-shadow-shadow-5 has-data-popup-open:bg-components-card-bg-alt has-data-popup-open:shadow-md has-data-popup-open:shadow-shadow-shadow-5 [@media(hover:none)]:bg-components-card-bg-alt',
        )}
      >
        {publishStatusId && (
          <CardStatus id={publishStatusId} data-testid="app-publish-status">
            {t(($) => $['common.unpublished'], { ns: 'workflow' })}
          </CardStatus>
        )}
        {isUnavailable ? (
          previewLockDialog ? (
            <DialogTrigger handle={previewLockDialog} render={unavailableButton} />
          ) : (
            unavailableButton
          )
        ) : (
          <AppCardInteractions
            app={app}
            dialogs={dialogs}
            onDelete={() => onDelete(itemRef.current)}
            stepByStepTourActionMenuOpen={stepByStepTourActionMenuOpen}
            stepByStepTourActionMenuHighlightPart={stepByStepTourActionMenuHighlightPart}
          >
            <StudioListLink
              href={appHref}
              aria-labelledby={appNameId}
              aria-describedby={describedBy}
              data-step-by-step-tour-target={stepByStepTourCardTarget}
              data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
              className={appCardClassName}
              {...intentHandlers}
            >
              {appCardContent}
            </StudioListLink>
          </AppCardInteractions>
        )}
        <div
          className={cn(
            'absolute inset-s-3 inset-e-3 bottom-9 flex h-6.5 min-w-0 items-start',
            disabledForPreview && 'pointer-events-none opacity-60',
          )}
        >
          <TagSelector
            type="app"
            disabled={disabledForPreview}
            targetId={app.id}
            contextLabel={app.name}
            value={app.tags ?? []}
            canBindOrUnbindTags={canBindOrUnbindTags}
            onOpenTagManagement={onOpenTagManagement}
          />
        </div>
        {disabledForPreview && (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-e-3 bottom-3 i-ri-lock-line size-4 text-text-tertiary"
          />
        )}
      </li>
    )
  },
)
