'use client'

import type { EnvironmentTrigger } from '@dify/contracts/enterprise-app-deploy/types.gen'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AccessPointCard } from '@/app/components/base/access-point/card'
import { consoleQuery } from '@/service/console'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { TriggerAccessPointList, TriggerAccessPointRow } from '../shared/trigger-access-point-list'
import { useAccessPointStatusLabel } from '../shared/use-access-point-status-label'

type EnvironmentProps = {
  appId: string
  environmentId: string
  environmentName?: string
  canManageAccessPoint: boolean
}

function EnvironmentTriggerItem({
  appId,
  environmentId,
  environmentName,
  canManageAccessPoint,
  paused = false,
  environmentEnabled,
  trigger,
  triggerPlugins,
}: EnvironmentProps & {
  paused?: boolean
  environmentEnabled: boolean
  trigger: EnvironmentTrigger
  triggerPlugins: TriggerWithProvider[]
}) {
  const { t } = useTranslation(['common'])
  const nodeId = trigger.node_id ?? ''
  const updateMutation = useMutation(
    consoleQuery.enterprise.appDeploy.accessService.updateEnvironmentTriggerNode.mutationOptions({
      meta: { errorMessage: t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }) },
      scope: { id: `environment-trigger-node:${appId}:${environmentId}:${nodeId}` },
    }),
  )
  const pendingStatus = updateMutation.variables?.body.status
  const status = updateMutation.isPending && pendingStatus ? pendingStatus : trigger.status

  return (
    <TriggerAccessPointRow
      title={trigger.title}
      triggerType={trigger.trigger_type}
      providerName={trigger.provider_name}
      webhookUrl={trigger.webhook_url || undefined}
      environmentName={environmentName}
      enabled={status === 'enabled'}
      inactive={!environmentEnabled}
      paused={paused}
      canManageAccessPoint={canManageAccessPoint}
      triggerPlugins={triggerPlugins}
      onEnabledChange={(nextEnabled) =>
        updateMutation.mutate({
          params: { app_id: appId, environment_id: environmentId, node_id: nodeId },
          body: { status: nextEnabled ? 'enabled' : 'disabled' },
        })
      }
    />
  )
}

export function EnvironmentTriggerCard({
  appId,
  environmentId,
  environmentName,
  canManageAccessPoint,
  highlighted,
  paused = false,
}: EnvironmentProps & { highlighted?: boolean; paused?: boolean }) {
  const { t } = useTranslation(['deployments', 'navigation', 'common'])
  const access = consoleQuery.enterprise.appDeploy.accessService
  const input = { params: { app_id: appId, environment_id: environmentId } }
  const triggersQuery = useQuery(access.listEnvironmentTriggers.queryOptions({ input }))
  const updateMutation = useMutation(
    access.updateEnvironmentTrigger.mutationOptions({
      meta: { errorMessage: t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }) },
      scope: { id: `environment-trigger:${appId}:${environmentId}` },
    }),
  )
  const { data: triggerPlugins = [] } = useQuery(allTriggerPluginsQueryOptions())
  const triggers = triggersQuery.data?.data ?? []
  const loading = triggersQuery.isPending
  const unavailable = triggersQuery.isError
  const active = !loading && !unavailable
  const pendingEnabled = updateMutation.variables?.body.enabled
  const enabled =
    updateMutation.isPending && pendingEnabled !== undefined
      ? pendingEnabled
      : Boolean(triggersQuery.data?.enabled)
  const enabledCount = enabled
    ? triggers.filter((trigger) => trigger.status === 'enabled').length
    : 0
  const status = loading
    ? 'loading'
    : unavailable
      ? 'unavailable'
      : !enabled
        ? 'disabled'
        : paused
          ? 'paused'
          : 'inService'
  const statusLabel = useAccessPointStatusLabel(status)

  return (
    <AccessPointCard
      title={t(($) => $['settings.trigger'], { ns: 'navigation' })}
      description={t(($) => $['studio.accessPoint.triggerDescription'], { ns: 'deployments' })}
      icon="i-custom-vender-integrations-trigger"
      status={status}
      statusLabel={statusLabel}
      highlighted={highlighted}
      switchDisabled={!canManageAccessPoint}
      switchLoading={updateMutation.isPending}
      onEnabledChange={
        active
          ? (nextEnabled) => {
              if (canManageAccessPoint)
                updateMutation.mutate({ ...input, body: { enabled: nextEnabled } })
            }
          : undefined
      }
    >
      <TriggerAccessPointList
        loading={loading}
        active={active}
        enabledCount={enabledCount}
        total={triggers.length}
      >
        {triggers.map((trigger) => (
          <EnvironmentTriggerItem
            key={`${environmentId}:${trigger.node_id}`}
            appId={appId}
            environmentId={environmentId}
            environmentName={environmentName}
            canManageAccessPoint={canManageAccessPoint}
            environmentEnabled={enabled}
            paused={paused}
            trigger={trigger}
            triggerPlugins={triggerPlugins}
          />
        ))}
      </TriggerAccessPointList>
    </AccessPointCard>
  )
}
