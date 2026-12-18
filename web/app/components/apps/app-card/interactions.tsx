'use client'

import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { MouseEvent, ReactElement } from 'react'
import type { AppListDialogHandles } from '../app-list-dialogs'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@langgenius/dify-ui/context-menu'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Toggle } from '@langgenius/dify-ui/toggle'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import {
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useAtomValue } from 'jotai'
import { useCallback, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { useTranslation } from 'react-i18next'
import { useExportAppDsl, useExportWorkflowAppDsl } from '@/app/components/app/use-export-app-dsl'
import { buildInstalledAppPath } from '@/app/components/explore/installed-app/routes'
import {
  getStepByStepTourMenuContentProps,
  useStepByStepTourControlledMenu,
} from '@/app/components/step-by-step-tour/menu'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useAsyncWindowOpen } from '@/hooks/use-async-window-open'
import { AccessMode } from '@/models/access-control'
import { useRouter } from '@/next/navigation'
import { consoleClient, consoleQuery } from '@/service/console'
import { getAppStarSequenceKey, getOptimisticAppStarred } from '@/service/console/policies/apps'
import {
  getLatestOptimisticSequence,
  getOptimisticSequenceVersion,
  isLatestOptimisticSequence,
  subscribeOptimisticSequence,
} from '@/service/optimistic-sequence'
import { getAppACLCapabilities, hasPermission } from '@/utils/permission'
import { basePath } from '@/utils/var'
import { showsAppPublishStatus } from '../app-type'

const OPERATIONS_MENU_POPUP_CLASS_NAME = 'min-w-[216px]'
const APP_MODES_REQUIRING_PUBLISHED_WORKFLOW_IN_EXPLORE = new Set<AppPartial['mode']>([
  'advanced-chat',
  'workflow',
] as const)

function requiresPublishedWorkflowInExplore(app: AppPartial) {
  return APP_MODES_REQUIRING_PUBLISHED_WORKFLOW_IN_EXPLORE.has(app.mode)
}

type AppCardOperationsMenuItemsProps = {
  app: AppPartial
  kind: 'context' | 'menu'
  shouldShowEditOption: boolean
  shouldShowDuplicateOption: boolean
  shouldShowExportOption: boolean
  shouldShowSwitchOption: boolean
  shouldShowAccessConfigOption: boolean
  shouldShowDeleteOption: boolean
  isExporting: boolean
  onEdit: () => void
  onDuplicate: () => void
  onExport: () => void
  onSwitch: () => void
  onDelete: () => void
  onAccessConfig: () => void
}

function AppCardOperationsMenuItems({
  app,
  kind,
  shouldShowEditOption,
  shouldShowDuplicateOption,
  shouldShowExportOption,
  shouldShowSwitchOption,
  shouldShowAccessConfigOption,
  shouldShowDeleteOption,
  isExporting,
  onEdit,
  onDuplicate,
  onExport,
  onSwitch,
  onDelete,
  onAccessConfig,
}: AppCardOperationsMenuItemsProps) {
  const { t } = useTranslation(['app', 'common', 'navigation'])
  const openAsyncWindow = useAsyncWindowOpen()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const isLocked = app.status === 'disabled'
  const { data: userCanAccessApp, isLoading: isGettingUserCanAccessApp } = useQuery(
    consoleQuery.enterprise.webAppAuth.isUserAllowedToAccessWebApp.queryOptions({
      input:
        systemFeatures.webapp_auth.enabled && !isLocked ? { query: { appId: app.id } } : skipToken,
    }),
  )
  const needsPublishBeforeExplore = requiresPublishedWorkflowInExplore(app) && !app.workflow?.id
  const shouldShowOpenInExploreOption =
    !isLocked &&
    !app.has_draft_trigger &&
    app.access_mode !== AccessMode.EXTERNAL_MEMBERS &&
    (needsPublishBeforeExplore ||
      !systemFeatures.webapp_auth.enabled ||
      (!isGettingUserCanAccessApp && Boolean(userCanAccessApp?.result)))
  const hasEditGroup = shouldShowEditOption
  const hasCreateExportGroup = shouldShowDuplicateOption || shouldShowExportOption
  const hasSwitchOrExploreGroup = shouldShowSwitchOption || shouldShowOpenInExploreOption
  const hasAccessDeleteGroup = shouldShowAccessConfigOption || shouldShowDeleteOption
  const ActionItem = kind === 'context' ? ContextMenuItem : MenuItem
  const ActionSeparator = kind === 'context' ? ContextMenuSeparator : MenuSeparator

  function handleMenuAction(event: MouseEvent<HTMLElement>, action: () => void) {
    event.stopPropagation()
    event.preventDefault()
    action()
  }

  async function handleOpenInstalledApp(event: MouseEvent<HTMLElement>) {
    event.stopPropagation()
    event.preventDefault()
    if (requiresPublishedWorkflowInExplore(app) && !app.workflow?.id) {
      toast.error(t(($) => $.notPublishedYet, { ns: 'app' }))
      return
    }

    try {
      await openAsyncWindow(
        async () => {
          const { installed_apps } = await consoleClient.installedApps.get({
            query: { app_id: app.id },
          })
          if (installed_apps?.length > 0)
            return `${basePath}${buildInstalledAppPath(installed_apps[0]!.id)}`
          throw new Error(t(($) => $.notPublishedYet, { ns: 'app' }))
        },
        {
          onError: (error) => {
            toast.error(`${error.message || error}`)
          },
        },
      )
    } catch (error: unknown) {
      const message = error instanceof Error ? error.message : String(error)
      toast.error(message)
    }
  }

  return (
    <>
      {shouldShowEditOption && (
        <ActionItem className="gap-2 px-3" onClick={(event) => handleMenuAction(event, onEdit)}>
          <span className="system-sm-regular text-text-secondary">
            {t(($) => $.editApp, { ns: 'app' })}
          </span>
        </ActionItem>
      )}
      {hasEditGroup &&
        (hasCreateExportGroup || hasSwitchOrExploreGroup || hasAccessDeleteGroup) && (
          <ActionSeparator />
        )}
      {shouldShowDuplicateOption && (
        <ActionItem
          className="gap-2 px-3"
          onClick={(event) => handleMenuAction(event, onDuplicate)}
        >
          <span className="system-sm-regular text-text-secondary">
            {t(($) => $.duplicate, { ns: 'app' })}
          </span>
        </ActionItem>
      )}
      {shouldShowExportOption && (
        <ActionItem
          className="gap-2 px-3"
          disabled={isExporting}
          onClick={(event) => handleMenuAction(event, onExport)}
        >
          <span className="system-sm-regular text-text-secondary">
            {t(($) => $.exportApp, { ns: 'app' })}
          </span>
        </ActionItem>
      )}
      {hasCreateExportGroup && (hasSwitchOrExploreGroup || hasAccessDeleteGroup) && (
        <ActionSeparator />
      )}
      {shouldShowSwitchOption && (
        <ActionItem className="gap-2 px-3" onClick={(event) => handleMenuAction(event, onSwitch)}>
          <span className="text-sm/5 text-text-secondary">{t(($) => $.switch, { ns: 'app' })}</span>
        </ActionItem>
      )}
      {shouldShowOpenInExploreOption && (
        <ActionItem className="gap-2 px-3" onClick={handleOpenInstalledApp}>
          <span className="system-sm-regular text-text-secondary">
            {t(($) => $.openInExplore, { ns: 'app' })}
          </span>
        </ActionItem>
      )}
      {hasSwitchOrExploreGroup && hasAccessDeleteGroup && <ActionSeparator />}
      {shouldShowAccessConfigOption && (
        <ActionItem
          className="gap-2 px-3"
          onClick={(event) => handleMenuAction(event, onAccessConfig)}
        >
          <span className="text-sm/5 text-text-secondary">
            {t(($) => $['settings.resourceAccess'], { ns: 'navigation' })}
          </span>
        </ActionItem>
      )}
      {shouldShowAccessConfigOption && shouldShowDeleteOption && <ActionSeparator />}
      {shouldShowDeleteOption && (
        <ActionItem
          variant="destructive"
          className="gap-2 px-3"
          onClick={(event) => handleMenuAction(event, onDelete)}
        >
          <span className="system-sm-regular">
            {t(($) => $['operation.delete'], { ns: 'common' })}
          </span>
        </ActionItem>
      )}
    </>
  )
}

type AppCardInteractionsProps = {
  app: AppPartial
  children: ReactElement
  dialogs: AppListDialogHandles
  onDelete: () => void
  stepByStepTourActionMenuOpen?: boolean
  stepByStepTourActionMenuHighlightPart?: string
}

export function AppCardInteractions({
  app,
  children,
  dialogs,
  onDelete,
  stepByStepTourActionMenuOpen = false,
  stepByStepTourActionMenuHighlightPart,
}: AppCardInteractionsProps) {
  const { t } = useTranslation(['app', 'common'])
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const { push } = useRouter()
  const handleStarError = useCallback(
    (error: unknown) => {
      toast.error(
        error instanceof Error ? error.message : t(($) => $['studio.starFailed'], { ns: 'app' }),
      )
    },
    [t],
  )
  const queryClient = useQueryClient()
  const starSequenceKey = getAppStarSequenceKey(app.id)
  useSyncExternalStore(
    useCallback(
      (onStoreChange) => subscribeOptimisticSequence(queryClient, starSequenceKey, onStoreChange),
      [queryClient, starSequenceKey],
    ),
    () => getOptimisticSequenceVersion(queryClient, starSequenceKey),
    () => getOptimisticSequenceVersion(queryClient, starSequenceKey),
  )
  const [localStarMutation, setLocalStarMutation] = useState<{
    token: symbol
    appId: string
    starred: boolean
    sequence: number | undefined
  } | null>(null)
  const pendingStarRef = useRef<{
    token: symbol
    appId: string
    sequence: number | undefined
  } | null>(null)
  const { mutateAsync: starAppAsync, isPending: isStarring } = useMutation(
    consoleQuery.apps.byAppId.star.post.mutationOptions({
      meta: { errorToast: false },
      onError: handleStarError,
    }),
  )
  const { mutateAsync: unstarAppAsync, isPending: isUnstarring } = useMutation(
    consoleQuery.apps.byAppId.star.delete.mutationOptions({
      meta: { errorToast: false },
      onError: handleStarError,
    }),
  )

  const operationsMenu = useStepByStepTourControlledMenu({
    allowTriggerCloseWhileControlled: false,
    controlledOpen: stepByStepTourActionMenuOpen,
  })
  const isOperationsMenuOpen = operationsMenu.open
  const { exportAppDsl, isExporting: isAppDslExporting } = useExportAppDsl()
  const { exportWorkflowAppDsl, isExporting: isWorkflowAppDslExporting } = useExportWorkflowAppDsl()
  const isExporting = isAppDslExporting || isWorkflowAppDslExporting
  const isLatestLocalSequence = useCallback(
    (sequence: number | undefined) =>
      sequence === undefined || isLatestOptimisticSequence(queryClient, starSequenceKey, sequence),
    [queryClient, starSequenceKey],
  )
  const hasLatestLocalStarMutation =
    (isStarring || isUnstarring) &&
    localStarMutation?.appId === app.id &&
    isLatestLocalSequence(localStarMutation.sequence)
  const isTogglingStar = hasLatestLocalStarMutation
  const isStarred = hasLatestLocalStarMutation
    ? localStarMutation.starred
    : (getOptimisticAppStarred(queryClient, app.id) ?? Boolean(app.is_starred))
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
  const canCreateApp = hasPermission(workspacePermissionKeys, 'app.create_and_management')

  const exportCheck = async () => {
    if (isExporting) return

    const isWorkflowApp = app.mode === 'workflow' || app.mode === 'advanced-chat'
    const result = isWorkflowApp
      ? await exportWorkflowAppDsl({ appId: app.id, appName: app.name })
      : await exportAppDsl({ appId: app.id, appName: app.name })
    if (result?.status === 'confirmation-required' && !dialogs.exportSecrets.isOpen)
      dialogs.exportSecrets.openWithPayload({ app, envList: result.secretEnvList })
  }

  const handleToggleStar = useCallback(
    (pressed: boolean) => {
      const pending = pendingStarRef.current
      if (pending?.appId === app.id && isLatestLocalSequence(pending.sequence)) return

      const token = Symbol('app-star-mutation')
      const mutateStar = pressed ? starAppAsync : unstarAppAsync
      const request = mutateStar({ params: { app_id: app.id } })
      const sequence = getLatestOptimisticSequence(queryClient, starSequenceKey)
      const nextPending = { token, appId: app.id, sequence }
      pendingStarRef.current = nextPending
      setLocalStarMutation({ ...nextPending, starred: pressed })
      void request.catch(noop).finally(() => {
        if (pendingStarRef.current?.token === token) pendingStarRef.current = null
        setLocalStarMutation((current) => (current?.token === token ? null : current))
      })
    },
    [app.id, isLatestLocalSequence, queryClient, starAppAsync, starSequenceKey, unstarAppAsync],
  )

  const isLocked = app.status === 'disabled'
  const shouldShowEditOption = !isLocked && appACLCapabilities.canEdit
  const shouldShowDuplicateOption = !isLocked && canCreateApp
  const shouldShowExportOption = appACLCapabilities.canImportExportDSL
  const shouldShowSwitchOption =
    shouldShowEditOption && (app.mode === 'completion' || app.mode === 'chat')
  const shouldShowAccessConfigOption = !isLocked && appACLCapabilities.canAccessConfig
  const shouldShowDeleteOption = appACLCapabilities.canDelete
  const shouldShowOperationsMenu =
    shouldShowEditOption ||
    shouldShowDuplicateOption ||
    shouldShowExportOption ||
    shouldShowSwitchOption ||
    shouldShowAccessConfigOption ||
    shouldShowDeleteOption
  const starToggleLabel = t(($) => $['studio.starApp'], { ns: 'app' })
  const starToggleAccessibleLabel = `${starToggleLabel}: ${app.name}`
  const operationsMenuItemsProps = {
    app,
    shouldShowEditOption,
    shouldShowDuplicateOption,
    shouldShowExportOption,
    shouldShowSwitchOption,
    shouldShowAccessConfigOption,
    shouldShowDeleteOption,
    isExporting,
    onEdit: () => dialogs.edit.openWithPayload(app),
    onDuplicate: () => dialogs.duplicate.openWithPayload(app),
    onExport: exportCheck,
    onSwitch: () => dialogs.switchApp.openWithPayload(app),
    onDelete,
    onAccessConfig: () => push(`/app/${app.id}/access-config`),
  }

  if (isLocked && !shouldShowOperationsMenu) return children

  return (
    <>
      {shouldShowOperationsMenu ? (
        <ContextMenu>
          <ContextMenuTrigger render={children} />
          <ContextMenuContent className={OPERATIONS_MENU_POPUP_CLASS_NAME}>
            <AppCardOperationsMenuItems kind="context" {...operationsMenuItemsProps} />
          </ContextMenuContent>
        </ContextMenu>
      ) : (
        children
      )}
      <div
        data-testid="app-card-actions"
        className={cn(
          'pointer-events-none absolute inset-e-[-0.5px] top-[-0.5px] flex h-16 w-30 items-start justify-end bg-[linear-gradient(67deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] p-2 opacity-0 rtl:bg-[linear-gradient(293deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)]',
          isOperationsMenuOpen || isExporting
            ? 'opacity-100'
            : 'group-focus-within:opacity-100 group-hover:opacity-100 has-data-popup-open:opacity-100 [@media(hover:none)]:opacity-100',
          showsAppPublishStatus(app) && '[@media(hover:none)]:top-5 [@media(hover:none)]:h-auto',
        )}
      >
        <div
          className={cn(
            'flex items-center overflow-hidden rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-lg backdrop-blur-xs',
            isOperationsMenuOpen || isExporting
              ? 'pointer-events-auto'
              : 'pointer-events-none group-focus-within:pointer-events-auto group-hover:pointer-events-auto has-data-popup-open:pointer-events-auto [@media(hover:none)]:pointer-events-auto',
          )}
        >
          {!isLocked && (
            <Tooltip>
              <TooltipTrigger
                render={
                  <Toggle
                    pressed={isStarred}
                    disabled={isTogglingStar}
                    onPressedChange={handleToggleStar}
                    render={
                      <IconButton
                        size="lg"
                        aria-label={starToggleAccessibleLabel}
                        className="group disabled:opacity-70"
                      >
                        <span
                          aria-hidden
                          className="i-custom-vender-solid-general-star size-4.5 text-text-tertiary group-data-pressed:text-text-warning-secondary"
                        />
                      </IconButton>
                    }
                  />
                }
              />
              <TooltipContent>{starToggleLabel}</TooltipContent>
            </Tooltip>
          )}
          {shouldShowOperationsMenu && (
            <Menu
              modal={false}
              open={isOperationsMenuOpen}
              onOpenChange={operationsMenu.onOpenChange}
            >
              <MenuTrigger
                render={
                  <IconButton
                    size="lg"
                    aria-label={t(($) => $['operation.moreActionsFor'], {
                      ns: 'common',
                      name: app.name,
                    })}
                    className="data-popup-open:bg-state-base-hover"
                  >
                    <span aria-hidden className="i-ri-more-fill size-4.5 text-text-tertiary" />
                  </IconButton>
                }
              />
              <MenuContent
                align="end"
                {...getStepByStepTourMenuContentProps({
                  highlightPart: stepByStepTourActionMenuHighlightPart,
                })}
                className={OPERATIONS_MENU_POPUP_CLASS_NAME}
              >
                <AppCardOperationsMenuItems kind="menu" {...operationsMenuItemsProps} />
              </MenuContent>
            </Menu>
          )}
        </div>
      </div>
    </>
  )
}
