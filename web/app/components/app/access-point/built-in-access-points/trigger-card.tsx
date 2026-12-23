'use client'

import type {
  AppDetailWithSite,
  WorkflowTriggerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { AccessPointCard } from '@/app/components/base/access-point/card'
import { useTriggerStatusStore } from '@/app/components/workflow/store/trigger-status'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { getErrorMessage } from '@/utils/error-message'
import { TriggerAccessPointList, TriggerAccessPointRow } from '../shared/trigger-access-point-list'
import { useAccessPointStatusLabel } from '../shared/use-access-point-status-label'

function TriggerAccessPointItem({
  appId,
  canManageAccessPoint,
  environmentName,
  paused = false,
  trigger,
  triggerPlugins,
}: {
  appId: string
  canManageAccessPoint: boolean
  environmentName?: string
  paused?: boolean
  trigger: WorkflowTriggerResponse
  triggerPlugins: TriggerWithProvider[]
}) {
  const { t } = useTranslation(['common'])
  const updateTriggerMutation = useMutation(
    consoleQuery.apps.byAppId.triggerEnable.post.mutationOptions({
      meta: { errorToast: false },
      scope: {
        id: `app-trigger-toggle:${appId}:${trigger.id}`,
      },
      onError: (error) => {
        toast.error(
          getErrorMessage(error) ??
            t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      },
    }),
  )
  const pendingEnabled = updateTriggerMutation.variables?.body.enable_trigger
  const enabled =
    updateTriggerMutation.isPending && pendingEnabled !== undefined
      ? pendingEnabled
      : trigger.status === 'enabled'
  const handleEnabledChange = (nextEnabled: boolean) => {
    updateTriggerMutation.mutate({
      params: {
        app_id: appId,
      },
      body: {
        trigger_id: trigger.id,
        enable_trigger: nextEnabled,
      },
    })
  }

  return (
    <TriggerAccessPointRow
      title={trigger.title}
      triggerType={trigger.trigger_type}
      providerName={trigger.provider_name ?? undefined}
      webhookUrl={trigger.webhook_url || undefined}
      environmentName={environmentName}
      enabled={enabled}
      paused={paused}
      canManageAccessPoint={canManageAccessPoint}
      triggerPlugins={triggerPlugins}
      onEnabledChange={handleEnabledChange}
    />
  )
}

type TriggerAccessPointCardProps = {
  appInfo: AppDetailWithSite
  availability: 'available' | 'loading' | 'unavailable'
  canManageAccessPoint: boolean
  environmentName?: string
  highlighted?: boolean
  paused?: boolean
}

export function TriggerAccessPointCard({
  appInfo,
  availability,
  canManageAccessPoint,
  environmentName,
  highlighted,
  paused = false,
}: TriggerAccessPointCardProps) {
  const { t } = useTranslation(['appOverview', 'deployments', 'navigation'])
  const { data: response, isLoading } = useQuery(
    consoleQuery.apps.byAppId.triggers.get.queryOptions({
      input: { params: { app_id: appInfo.id } },
      enabled: !!appInfo.id,
    }),
  )
  const { data: triggerPlugins = [] } = useQuery(allTriggerPluginsQueryOptions())
  const setTriggerStatuses = useTriggerStatusStore((state) => state.setTriggerStatuses)
  const triggers = useMemo(() => response?.data ?? [], [response?.data])
  const loading = availability === 'loading' || isLoading
  const active = availability === 'available' && !loading
  const enabledCount = triggers.filter((trigger) => trigger.status === 'enabled').length
  const showPaused = active && paused && enabledCount > 0
  const status = loading ? 'loading' : !active ? 'unavailable' : showPaused ? 'paused' : 'inService'
  const statusLabel = useAccessPointStatusLabel(status)

  useEffect(() => {
    if (!triggers.length) return

    setTriggerStatuses(
      triggers.reduce(
        (statuses, trigger) => {
          statuses[trigger.node_id] = trigger.status === 'enabled' ? 'enabled' : 'disabled'
          return statuses
        },
        {} as Record<string, 'disabled' | 'enabled'>,
      ),
    )
  }, [setTriggerStatuses, triggers])

  return (
    <AccessPointCard
      title={t(($) => $['settings.trigger'], { ns: 'navigation' })}
      description={t(($) => $['studio.accessPoint.triggerDescription'], {
        ns: 'deployments',
      })}
      icon="i-custom-vender-integrations-trigger"
      status={status}
      statusLabel={statusLabel}
      highlighted={highlighted}
      showStatus={!active || showPaused}
    >
      <TriggerAccessPointList
        loading={loading}
        active={active}
        enabledCount={enabledCount}
        total={triggers.length}
      >
        {triggers.map((trigger) => (
          <TriggerAccessPointItem
            key={trigger.id}
            appId={appInfo.id}
            canManageAccessPoint={canManageAccessPoint}
            environmentName={environmentName}
            paused={paused}
            trigger={trigger}
            triggerPlugins={triggerPlugins}
          />
        ))}
      </TriggerAccessPointList>
    </AccessPointCard>
  )
}
