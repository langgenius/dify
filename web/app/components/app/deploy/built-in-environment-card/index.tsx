'use client'

import type { WorkflowVersion } from '@dify/contracts/enterprise-app-deploy/types.gen'
import type { Node } from '@/app/components/workflow/types'
import { RuntimeState } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { AlertDialog } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useMutation, useQuery, useQueryClient, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { memo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getAccessPointHref } from '@/app/components/app/access-point/routes'
import { BlockEnum, isTriggerNode } from '@/app/components/workflow/types'
import useTimestamp from '@/hooks/use-timestamp'
import { ACCESS_POINT_ORDER } from '@/models/app-access-point'
import { useParams } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { appWorkflowQueryOptions } from '@/service/workflow-queries'
import { AccessPointIcon } from '../shared/access-point-icon'
import { PauseConfirmDialogContent } from '../shared/pause-confirm-dialog'
import { RuntimeStateIndicator } from '../shared/runtime-state'
import { PausedStateIndicator } from '../shared/suspension-notice'
import { VersionLabel } from '../shared/version-label'
import { builtInSuspensionAtom } from '../state'

function Divider() {
  return (
    <div aria-hidden className="i-custom-vender-deploy-line-5 hidden h-10 w-3 shrink-0 lg:block" />
  )
}

export const BuiltInEnvironmentCard = memo(
  ({ canViewAccessPoint }: { canViewAccessPoint: boolean }) => {
    const { t } = useTranslation(['deployments'])
    const { formatTime } = useTimestamp()
    const { appId } = useParams<{ appId: string }>()
    const { data: appDetail } = useSuspenseQuery(
      consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
    )
    const { data: publishedWorkflow } = useQuery(appWorkflowQueryOptions(appId))
    const { data: mcpServerDetail } = useQuery(
      consoleQuery.apps.byAppId.server.get.queryOptions({
        input: { params: { app_id: appId } },
      }),
    )
    const builtInSuspension = useAtomValue(builtInSuspensionAtom)
    const pauseTriggerRef = useRef<HTMLButtonElement | null>(null)
    const pauseSubmittingRef = useRef(false)
    const [pauseSession, setPauseSession] = useState<{
      open: boolean
      appId: string
      appName: string
    }>()
    const queryClient = useQueryClient()
    const invalidate = () =>
      invalidateQueryKeys(queryClient, [consoleQuery.enterprise.appDeploy.deploymentService.key()])
    const suspend = useMutation(
      consoleQuery.enterprise.appDeploy.deploymentService.suspendBuiltInApp.mutationOptions({
        onSuccess: invalidate,
        onSettled: () => {
          pauseSubmittingRef.current = false
        },
      }),
    )
    const resume = useMutation(
      consoleQuery.enterprise.appDeploy.deploymentService.resumeBuiltInApp.mutationOptions({
        onSuccess: invalidate,
      }),
    )
    const suspendedAt = builtInSuspension?.suspended_at
    const suspended = Boolean(builtInSuspension?.suspended || suspendedAt)
    const suspensionPending = suspend.isPending || resume.isPending
    const handleToggleSuspension = () => {
      const input = { params: { app_id: appId } }
      if (suspended) resume.mutate(input)
      else setPauseSession({ open: true, appId, appName: appDetail.name })
    }
    const confirmPause = () => {
      if (!pauseSession?.open || pauseSubmittingRef.current || suspensionPending) return
      pauseSubmittingRef.current = true
      suspend.mutate(
        { params: { app_id: pauseSession.appId } },
        {
          onSuccess: () => setPauseSession((session) => session && { ...session, open: false }),
        },
      )
    }
    const publishedNodes = Array.isArray(publishedWorkflow?.graph.nodes)
      ? (publishedWorkflow.graph.nodes as Node[])
      : []
    const hasStartNode = publishedNodes.some((node) => node.data.type === BlockEnum.Start)
    const hasTriggerNode = publishedNodes.some((node) => isTriggerNode(node.data.type))
    const serviceModeAvailable = Boolean(publishedWorkflow && hasStartNode && !hasTriggerNode)
    const activeAccessPoints = {
      mcp: serviceModeAvailable && mcpServerDetail?.status === 'active',
      serviceApi: serviceModeAvailable && appDetail.enable_api,
      trigger: Boolean(publishedWorkflow && hasTriggerNode),
      webApp: serviceModeAvailable && appDetail.enable_site,
    }
    const publishedBy = publishedWorkflow?.created_by?.name ?? '--'
    const updatedBy = publishedWorkflow?.updated_by?.name ?? publishedBy
    const publishedVersion: WorkflowVersion | undefined = publishedWorkflow
      ? {
          created_at: publishedWorkflow.created_at,
          created_by: publishedWorkflow.created_by ?? undefined,
          id: publishedWorkflow.id,
          marked_comment: publishedWorkflow.marked_comment,
          marked_name: publishedWorkflow.marked_name,
          version: publishedWorkflow.version,
          version_number: publishedWorkflow.version_number ?? undefined,
        }
      : undefined

    return (
      <section
        aria-labelledby="built-in-environment-title"
        className={cn(
          'shrink-0 rounded-[14px] p-1',
          suspended
            ? 'border border-state-warning-active bg-state-warning-hover'
            : 'bg-background-section',
        )}
      >
        <div className="flex flex-col gap-2.5 rounded-[10px] border-[0.5px] border-divider-subtle bg-components-panel-bg p-4">
          {/* Icon */}
          <div className="flex size-9 items-center justify-center rounded-lg border-[0.5px] border-divider-regular">
            <span aria-hidden className="i-ri-instance-line size-5 text-text-secondary" />
          </div>
          {/* Info */}
          <div className="flex flex-wrap items-center gap-x-10 gap-y-4">
            <div className="flex min-w-0 flex-col gap-1">
              <h2 id="built-in-environment-title" className="system-md-semibold text-text-primary">
                {t(($) => $['studio.builtInTitle'])}
              </h2>
              <p className="system-xs-regular wrap-break-word text-text-tertiary">
                {t(($) => $['studio.builtInDescription'])}
              </p>
            </div>
            <Divider />
            <div className="flex min-w-0 flex-col gap-1">
              <div className="system-2xs-medium-uppercase text-text-tertiary">
                {t(($) => $['studio.liveVersion'])}
              </div>
              <VersionLabel version={publishedVersion} isLatest />
            </div>
            <Divider />
            <div className="flex flex-col gap-1">
              <div className="system-xs-medium-uppercase text-text-tertiary">
                {t(($) => $['studio.accessPoints'])}
              </div>
              <div className="flex items-center gap-1">
                {ACCESS_POINT_ORDER.map((accessPoint) => (
                  <AccessPointIcon
                    key={accessPoint}
                    accessPoint={accessPoint}
                    active={activeAccessPoints[accessPoint]}
                    paused={suspended}
                    href={
                      canViewAccessPoint
                        ? getAccessPointHref(appId, 'built-in', accessPoint)
                        : undefined
                    }
                  />
                ))}
              </div>
            </div>
            <Button
              ref={pauseTriggerRef}
              size="small"
              variant="secondary"
              disabled={suspensionPending}
              focusableWhenDisabled
              className="ms-auto shrink-0 gap-1 px-2"
              onClick={handleToggleSuspension}
            >
              <span
                aria-hidden
                className={cn(
                  suspended ? 'i-ri-play-circle-line' : 'i-ri-pause-circle-line',
                  'size-3.5 shrink-0',
                )}
              />
              {suspended ? t(($) => $['studio.resume']) : t(($) => $['studio.suspend'])}
            </Button>
          </div>
        </div>
        {/* Status and updated time */}
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2.5">
          <span role="status" aria-atomic="true">
            {suspended ? (
              <PausedStateIndicator
                suspendedAt={suspendedAt}
                suspendedBy={builtInSuspension?.suspended_by}
              />
            ) : (
              <RuntimeStateIndicator runtimeState={RuntimeState.RUNTIME_STATE_RUNNING} />
            )}
          </span>
          <p className="system-xs-regular wrap-break-word text-text-tertiary">
            {publishedWorkflow
              ? t(($) => $['studio.updatedAtBy'], {
                  name: updatedBy,
                  time: formatTime(publishedWorkflow.updated_at, 'MM-DD HH:mm'),
                })
              : '--'}
          </p>
        </div>
        <AlertDialog
          open={pauseSession?.open ?? false}
          onOpenChange={(open, details) => {
            if (open) return
            if (pauseSubmittingRef.current) details.cancel()
            else setPauseSession((session) => session && { ...session, open: false })
          }}
          onOpenChangeComplete={(open) => {
            if (!open) setPauseSession((session) => (session?.open ? session : undefined))
          }}
        >
          {pauseSession && (
            <PauseConfirmDialogContent
              appName={pauseSession.appName}
              environmentName={t(($) => $['studio.pauseConfirm.builtIn'])}
              finalFocus={pauseTriggerRef}
              isPending={suspend.isPending}
              onConfirm={confirmPause}
            />
          )}
        </AlertDialog>
      </section>
    )
  },
)

BuiltInEnvironmentCard.displayName = 'BuiltInEnvironmentCard'
