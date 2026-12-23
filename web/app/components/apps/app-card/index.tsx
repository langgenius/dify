'use client'

import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { AppListDialogHandles } from '../app-list-dialogs'
import type { WorkflowOnlineUser } from '@/models/app'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useSuspenseQuery } from '@tanstack/react-query'
import { uniqBy } from 'es-toolkit'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import {
  ResourceCard,
  ResourceCardButton,
  ResourceCardDescription,
  ResourceCardFooter,
  ResourceCardFooterSeparator,
  ResourceCardFooterText,
  ResourceCardHeader,
  ResourceCardHeading,
  ResourceCardLink,
  ResourceCardTags,
  ResourceCardTitle,
} from '@/app/components/base/resource-card'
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
import { AppPublishStatus } from '../app-publish-status'
import { showsAppPublishStatus } from '../app-type'
import { StudioListLink } from '../list-navigation'
import { AppCardInteractions } from './interactions'

const EMPTY_ONLINE_USERS: WorkflowOnlineUser[] = []

type AppCardProps = {
  app: AppPartial
  planLockDialog?: DialogHandle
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
    planLockDialog,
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
    const { t } = useTranslation(['app', 'common', 'time'])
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
    const isLocked = app.status === 'disabled'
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
        case 'agent':
        case 'channel':
        case 'rag-pipeline':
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
    const appHref = getRedirectionPath(app, maintainerPermissionOptions)
    const showPreviewOnlyAccessWarning = useCallback(() => {
      toast.warning(t(($) => $.noAccessResourcePermission, { ns: 'app' }))
    }, [t])
    const intentHandlers = usePrefetchOnIntent({
      href: appHref,
      enabled: !isPreviewOnly && !isLocked && Boolean(app.id),
      getQueries: () => [
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: app.id } },
        }),
      ],
    })
    const entryContent = (
      <>
        <ResourceCardHeader
          className={
            showsAppPublishStatus(app) && (!isPreviewOnly || isLocked)
              ? '[@media(hover:none)]:pe-22'
              : undefined
          }
        >
          <div className="relative shrink-0">
            <AppIcon size="large" icon={app} />
            <AppTypeIcon
              type={app.mode}
              wrapperClassName="absolute -end-0.5 -bottom-0.5 size-4 shadow-sm"
              className="size-3"
            />
          </div>
          <ResourceCardHeading className="gap-1">
            <ResourceCardTitle render={<h3>{app.name}</h3>} />
            <p className="truncate system-2xs-medium-uppercase text-text-tertiary">
              {appModeLabel}
            </p>
          </ResourceCardHeading>
          {onlinePresenceUsers.length > 0 && (
            <CollaboratorAvatarStack
              collaborators={onlinePresenceUsers}
              size="xxs"
              maxVisible={3}
            />
          )}
        </ResourceCardHeader>
        <ResourceCardDescription>{app.description}</ResourceCardDescription>
      </>
    )

    return (
      <ResourceCard ref={itemRef} interactive={!isPreviewOnly && !isLocked} dimmed={isLocked}>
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
            stepByStepTourActionMenuOpen={stepByStepTourActionMenuOpen}
            stepByStepTourActionMenuHighlightPart={stepByStepTourActionMenuHighlightPart}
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
                render={<StudioListLink href={appHref} />}
                data-step-by-step-tour-target={stepByStepTourCardTarget}
                data-step-by-step-tour-highlight-part={stepByStepTourCardHighlightPart}
                {...intentHandlers}
              >
                {entryContent}
              </ResourceCardLink>
            )}
          </AppCardInteractions>
        )}
        <ResourceCardTags>
          <TagSelector
            type="app"
            targetId={app.id}
            contextLabel={app.name}
            value={app.tags ?? []}
            canBindOrUnbindTags={canBindOrUnbindTags}
            onOpenTagManagement={onOpenTagManagement}
          />
        </ResourceCardTags>
        <ResourceCardFooter className={isLocked ? 'gap-1 pe-10' : 'gap-1'}>
          {app.author_name && (
            <>
              <ResourceCardFooterText>{app.author_name}</ResourceCardFooterText>
              <ResourceCardFooterSeparator className="text-text-tertiary" />
            </>
          )}
          <ResourceCardFooterText>{editTimeText}</ResourceCardFooterText>
        </ResourceCardFooter>
        {isLocked && (
          <span
            aria-hidden
            className="pointer-events-none absolute inset-e-3 bottom-3 i-ri-lock-line size-4 text-text-tertiary"
          />
        )}
      </ResourceCard>
    )
  },
)
