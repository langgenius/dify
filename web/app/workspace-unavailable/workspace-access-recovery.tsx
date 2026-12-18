'use client'

import { Button } from '@langgenius/dify-ui/button'
import { Select, SelectIcon, SelectTrigger } from '@langgenius/dify-ui/select'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useEffect, useId, useRef, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import { WorkplaceSelectorContent } from '@/app/components/header/account-menu/workplace-selector'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { getHttpErrorStatus } from '@/service/http-error'
import { useRequestErrorMessage } from '@/service/use-request-error-message'
import { returnToConsole } from './return-to-console'
import { WorkspaceCreationMenu } from './workspace-creation-menu'

export function WorkspaceAccessRecovery() {
  const { t } = useTranslation(['navigation', 'billing', 'common'])
  const switchLabelId = useId()
  const focusSwitchTriggerOnMountRef = useRef(false)
  const [workspaceChoicesOpen, setWorkspaceChoicesOpen] = useState<boolean>()
  const workspacesQuery = useQuery(
    consoleQuery.workspaces.get.queryOptions({
      meta: { errorToast: false },
      refetchOnWindowFocus: 'always',
    }),
  )
  const { data: profile, refetch: refreshProfile } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: ({ profile }) => profile,
    refetchOnWindowFocus: 'always',
  })
  const reconcileWorkspaces = () => Promise.all([refreshProfile(), workspacesQuery.refetch()])
  const reconcileCreationConflict = async () => {
    setWorkspaceChoicesOpen(false)
    focusSwitchTriggerOnMountRef.current = true
    const [, workspaces] = await reconcileWorkspaces()
    if (
      workspaces.isError ||
      !workspaces.data?.workspaces.some((item) => item.member_status === 'active')
    )
      focusSwitchTriggerOnMountRef.current = false
  }
  const switchWorkspace = useMutation(
    consoleQuery.workspaces.switch.post.mutationOptions({
      meta: { errorToast: false },
      onSuccess: returnToConsole,
      onError: (error) => {
        const status = getHttpErrorStatus(error)
        if (status === 403 || status === 404) return reconcileWorkspaces()
      },
    }),
  )
  const currentSeatAvailable = profile.current_workspace_member_status === 'active'
  useEffect(() => {
    if (currentSeatAvailable) returnToConsole()
  }, [currentSeatAvailable])

  const error = useRequestErrorMessage(
    switchWorkspace.error ?? (workspacesQuery.isLoadingError ? workspacesQuery.error : null),
  )
  if (currentSeatAvailable) return null

  const workspaces = workspacesQuery.data?.workspaces ?? []
  // The listing omits the current marker for disabled seats. The profile still identifies it.
  const currentWorkspaceId =
    profile.current_workspace_id ?? workspaces.find((workspace) => workspace.current)?.id
  const listedCurrentWorkspace = workspaces.find((workspace) => workspace.id === currentWorkspaceId)
  const workspaceName = profile.current_workspace_name ?? listedCurrentWorkspace?.name
  const currentWorkspace = currentWorkspaceId
    ? { id: currentWorkspaceId, name: workspaceName }
    : undefined
  const switchDestinations = workspaces.filter(
    (workspace) => workspace.id !== currentWorkspaceId && workspace.member_status !== 'disabled',
  )
  const planLimited = profile.current_workspace_member_status === 'disabled'
  const canSwitchWorkspace = switchDestinations.length > 0
  const switching = switchWorkspace.isPending || switchWorkspace.isSuccess

  return (
    <main className="row-start-2 flex min-w-0 flex-col items-center gap-10 p-4 text-center">
      <div className="flex w-full max-w-220 flex-col items-center gap-3">
        <DifyLogo alt="Dify" />
        <div className="flex flex-col gap-1.5">
          <h1 className="text-xl/10 font-semibold text-text-primary">
            {planLimited
              ? t(($) => $['workspaceUnavailable.planLimitTitle'])
              : t(($) => $['workspaceUnavailable.title'])}
          </h1>
          <div className="system-md-regular leading-4.25 wrap-break-word text-text-tertiary">
            <p>
              {workspaceName ? (
                <Trans
                  ns="navigation"
                  i18nKey={($) =>
                    planLimited
                      ? $['workspaceUnavailable.planLimitDescription']
                      : $['workspaceUnavailable.description']
                  }
                  values={{ workspaceName }}
                  components={{
                    workspace: <strong className="font-semibold text-text-secondary" />,
                  }}
                />
              ) : planLimited ? (
                t(($) => $['workspaceUnavailable.planLimitDescriptionWithoutName'])
              ) : (
                t(($) => $['workspaceUnavailable.descriptionWithoutName'])
              )}
            </p>
            {planLimited && <p>{t(($) => $['workspaceUnavailable.planLimitHelp'])}</p>}
          </div>
        </div>
      </div>
      <div className="flex min-w-0 flex-col items-center gap-2">
        {workspacesQuery.data !== undefined && !canSwitchWorkspace ? (
          <WorkspaceCreationMenu
            currentWorkspace={currentWorkspace}
            onEligibilityChanged={reconcileCreationConflict}
          />
        ) : (
          <Select<string>
            value={currentWorkspaceId ?? null}
            open={canSwitchWorkspace && !switching && (workspaceChoicesOpen ?? planLimited)}
            onOpenChange={setWorkspaceChoicesOpen}
            modal={false}
            onValueChange={(workspaceId) => {
              if (!workspaceId || switching) return
              if (!switchDestinations.some((workspace) => workspace.id === workspaceId)) return
              switchWorkspace.mutate({ body: { tenant_id: workspaceId } })
            }}
          >
            <SelectTrigger
              ref={(trigger) => {
                if (!trigger || !focusSwitchTriggerOnMountRef.current) return
                focusSwitchTriggerOnMountRef.current = false
                trigger.focus()
              }}
              size="lg"
              disabled={!canSwitchWorkspace || switching}
              aria-labelledby={switchLabelId}
              className="w-fit gap-0 bg-components-button-tertiary-bg ps-4 pe-2 system-md-medium text-components-button-tertiary-text data-placeholder:text-components-button-tertiary-text data-popup-open:bg-components-button-tertiary-bg-hover"
            >
              <span id={switchLabelId}>{t(($) => $['workspaceUnavailable.switchWorkspace'])}</span>
              <SelectIcon>
                <span
                  aria-hidden
                  className="i-ri-arrow-down-s-line size-5 text-components-button-tertiary-text group-data-popup-open/select-trigger:rotate-180 forced-colors:text-inherit"
                />
              </SelectIcon>
            </SelectTrigger>
            <WorkplaceSelectorContent
              workspaces={[...workspaces].sort(
                (a, b) => Number(b.id === currentWorkspaceId) - Number(a.id === currentWorkspaceId),
              )}
              unavailableWorkspace={
                currentWorkspace && {
                  id: currentWorkspace.id,
                  label: t(($) => $['plansCommon.unavailable'], { ns: 'billing' }),
                }
              }
              align="center"
              sideOffset={6}
              popupClassName="w-[min(20rem,var(--available-width))]"
            />
          </Select>
        )}
        {error && (
          <p role="alert" className="system-sm-regular text-text-destructive">
            {error}
          </p>
        )}
        {workspacesQuery.isLoadingError && (
          <Button variant="ghost" onClick={() => void reconcileWorkspaces()}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        )}
      </div>
    </main>
  )
}
