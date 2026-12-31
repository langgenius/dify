import type {
  AppDetailWithSite,
  WorkflowTriggerResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch, SwitchSkeleton } from '@langgenius/dify-ui/switch'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { AccessPointCard, AccessPointEmptyContent } from '@/app/components/base/access-point/card'
import { TextLink } from '@/app/components/base/text-link'
import BlockIcon from '@/app/components/workflow/block-icon'
import { useTriggerStatusStore } from '@/app/components/workflow/store/trigger-status'
import { BlockEnum } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { allTriggerPluginsQueryOptions } from '@/service/trigger-queries'
import { canFindTool } from '@/utils'
import { getErrorMessage } from '@/utils/error-message'
import { useAccessPointStatusLabel } from '../shared/use-access-point-status-label'

function TriggerIcon({
  trigger,
  triggerPlugins,
}: {
  trigger: WorkflowTriggerResponse
  triggerPlugins: TriggerWithProvider[]
}) {
  const blockType =
    trigger.trigger_type === 'trigger-schedule'
      ? BlockEnum.TriggerSchedule
      : trigger.trigger_type === 'trigger-plugin'
        ? BlockEnum.TriggerPlugin
        : BlockEnum.TriggerWebhook
  const pluginTrigger =
    trigger.trigger_type === 'trigger-plugin' && trigger.provider_name
      ? triggerPlugins.find(
          (candidate) =>
            canFindTool(candidate.id, trigger.provider_name) ||
            candidate.id.includes(trigger.provider_name) ||
            candidate.name === trigger.provider_name,
        )
      : undefined

  return (
    <span>
      <BlockIcon
        type={blockType}
        size="md"
        toolIcon={pluginTrigger?.icon}
        toolIconDark={pluginTrigger?.icon_dark}
      />
    </span>
  )
}

function TriggerAccessPointItem({
  appId,
  canManageAccessPoint,
  trigger,
  triggerPlugins,
}: {
  appId: string
  canManageAccessPoint: boolean
  trigger: WorkflowTriggerResponse
  triggerPlugins: TriggerWithProvider[]
}) {
  const { t } = useTranslation(['agentV2', 'appOverview', 'common'])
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
  const statusLabel = enabled
    ? t(($) => $['agentDetail.access.status.inService'], {
        ns: 'agentV2',
      })
    : t(($) => $['overview.status.disable'], {
        ns: 'appOverview',
      })

  const handleEnabledChange = (nextEnabled: boolean) => {
    if (!canManageAccessPoint) return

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
    <div className="flex min-h-11 items-center gap-3 rounded-lg px-2 py-1.5 hover:bg-state-base-hover">
      <TriggerIcon trigger={trigger} triggerPlugins={triggerPlugins} />
      <span className="w-28 shrink-0 truncate system-sm-medium text-text-secondary">
        {trigger.title}
      </span>
      <span className="min-w-0 flex-1 truncate system-xs-regular text-text-tertiary">
        {trigger.provider_name}
      </span>
      <span
        className={`flex shrink-0 items-center gap-1 system-xs-semibold-uppercase ${
          enabled ? 'text-text-secondary' : 'text-text-tertiary'
        }`}
      >
        <StatusDot size="sm" status={enabled ? 'success' : 'disabled'} />
        {statusLabel}
      </span>
      <Switch
        checked={enabled}
        disabled={!canManageAccessPoint}
        aria-label={trigger.title}
        onCheckedChange={handleEnabledChange}
      />
    </div>
  )
}

type TriggerAccessPointCardProps = {
  appInfo: AppDetailWithSite
  availability: 'available' | 'loading' | 'unavailable'
  canManageAccessPoint: boolean
  canReadTriggers: boolean
  highlighted?: boolean
}

export function TriggerAccessPointCard({
  appInfo,
  availability,
  canManageAccessPoint,
  canReadTriggers,
  highlighted,
}: TriggerAccessPointCardProps) {
  const { t } = useTranslation(['app', 'appOverview', 'deployments', 'navigation'])
  const docLink = useDocLink()
  const { data: response, isLoading } = useQuery(
    consoleQuery.apps.byAppId.triggers.get.queryOptions({
      input: { params: { app_id: appInfo.id } },
      enabled: !!appInfo.id && canReadTriggers,
    }),
  )
  const { data: triggerPlugins = [] } = useQuery(allTriggerPluginsQueryOptions())
  const setTriggerStatuses = useTriggerStatusStore((state) => state.setTriggerStatuses)
  const triggers = useMemo(() => response?.data ?? [], [response?.data])
  const loading = canReadTriggers && (availability === 'loading' || isLoading)
  const active = canReadTriggers && availability === 'available' && !loading
  const status = loading ? 'loading' : active ? 'inService' : 'unavailable'
  const statusLabel = useAccessPointStatusLabel(status)
  const enabledCount = triggers.filter((trigger) => trigger.status === 'enabled').length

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
      showStatus={!active}
    >
      {loading && (
        <div className="flex flex-col px-4 py-3">
          <div className="flex h-6 items-center">
            <SkeletonText className="w-24 system-xs-medium-uppercase" />
          </div>
          <div className="mt-1 flex flex-col gap-1">
            {Array.from({ length: 2 }, (_, index) => (
              <div key={index} className="flex min-h-11 items-center gap-3 rounded-lg px-2 py-1.5">
                <Skeleton className="size-6 rounded-lg" />
                <div className="w-28 shrink-0">
                  <SkeletonText className="w-20 system-sm-medium" />
                </div>
                <div className="min-w-0 flex-1">
                  <SkeletonText className="w-16 system-xs-regular" />
                </div>
                <SkeletonText className="w-16 shrink-0 system-xs-semibold-uppercase" />
                <SwitchSkeleton />
              </div>
            ))}
          </div>
        </div>
      )}
      {!canReadTriggers && (
        <AccessPointEmptyContent>
          {t(($) => $.noAccessResourcePermission, { ns: 'app' })}
        </AccessPointEmptyContent>
      )}
      {canReadTriggers && !loading && (!active || triggers.length === 0) && (
        <AccessPointEmptyContent>
          <span>
            {t(($) => $['overview.triggerInfo.triggerStatusDescription'], {
              ns: 'appOverview',
            })}{' '}
            <TextLink href={docLink('/use-dify/nodes/trigger/overview')} target="_blank">
              {t(($) => $['overview.triggerInfo.learnAboutTriggers'], {
                ns: 'appOverview',
              })}
            </TextLink>
          </span>
        </AccessPointEmptyContent>
      )}
      {active && triggers.length > 0 && (
        <div className="flex flex-col px-4 py-3">
          <div className="flex h-6 items-center system-xs-medium-uppercase text-text-secondary">
            {t(($) => $['studio.accessPoint.triggerEnabledCount'], {
              ns: 'deployments',
              enabled: enabledCount,
              total: triggers.length,
            })}
          </div>
          <div className="mt-1 flex flex-col gap-1">
            {triggers.map((trigger) => (
              <TriggerAccessPointItem
                key={trigger.id}
                appId={appInfo.id}
                canManageAccessPoint={canManageAccessPoint}
                trigger={trigger}
                triggerPlugins={triggerPlugins}
              />
            ))}
          </div>
        </div>
      )}
    </AccessPointCard>
  )
}
