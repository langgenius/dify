'use client'

import { Button } from '@langgenius/dify-ui/button'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import { toast } from '@/app/notifications'
import { useCloudSandboxPlanStatus } from '@/features/logs/filters/cloud-sandbox-retention'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'

type ServiceApiLogDeletionSettingProps = {
  appId: string
  canManage: boolean
}

export function ServiceApiLogDeletionSetting({
  appId,
  canManage,
}: ServiceApiLogDeletionSettingProps) {
  const { t } = useTranslation(['appOverview', 'common', 'deployments'])
  const labelId = useId()
  const planState = useCloudSandboxPlanStatus()

  const settingsQuery = useQuery(
    consoleQuery.apps.byAppId.apiLogDeletionEnable.get.queryOptions({
      input: canManage ? { params: { app_id: appId } } : skipToken,
      meta: { errorToast: false },
    }),
  )

  const toggleMutation = useMutation(
    consoleQuery.apps.byAppId.apiLogDeletionEnable.post.mutationOptions({
      meta: { errorToast: false },
      scope: {
        id: `app-api-log-deletion-toggle:${appId}`,
      },
      onError: (error) => {
        toast.error(
          getErrorMessage(error) ??
            t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      },
    }),
  )

  if (!canManage) return null

  const pendingEnabled = toggleMutation.variables?.body.enable_api_log_deletion
  const optimisticEnabled =
    toggleMutation.isPending && pendingEnabled !== undefined
      ? pendingEnabled
      : Boolean(settingsQuery.data?.enable_api_log_deletion)

  const isLoading = settingsQuery.isPending
  const enableBlockedByPlan = planState === 'sandbox' && !optimisticEnabled
  const planPendingForEnable = planState === 'pending' && !optimisticEnabled
  const switchDisabled =
    isLoading || settingsQuery.isError || enableBlockedByPlan || planPendingForEnable

  const handleCheckedChange = (enabled: boolean) => {
    if (switchDisabled) return
    if (enabled && planState !== 'unrestricted') return

    toggleMutation.mutate({
      params: { app_id: appId },
      body: { enable_api_log_deletion: enabled },
    })
  }

  const switchControl = (
    <Switch
      checked={optimisticEnabled}
      disabled={switchDisabled && !enableBlockedByPlan}
      loading={toggleMutation.isPending}
      {...(enableBlockedByPlan
        ? { readOnly: true, 'aria-disabled': true, 'data-disabled': '' }
        : {})}
      aria-labelledby={labelId}
      onCheckedChange={handleCheckedChange}
    />
  )

  return (
    <div className="-mt-1 px-4 pb-3" aria-busy={isLoading || undefined}>
      <div className="flex min-h-9 items-center justify-between gap-3 rounded-lg border-[0.5px] border-divider-subtle bg-background-section px-2.5 py-2">
        <div className="min-w-0 flex-1">
          <div id={labelId} className="system-xs-medium text-text-secondary">
            {t(($) => $['overview.apiInfo.logDeletion.title'], { ns: 'appOverview' })}
          </div>
          {settingsQuery.isError && (
            <p role="alert" className="mt-0.5 system-xs-regular text-text-destructive">
              {t(($) => $['common.loadFailed'], { ns: 'deployments' })}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {settingsQuery.isError ? (
            <Button
              variant="secondary"
              size="small"
              loading={settingsQuery.isFetching}
              onClick={() => {
                void settingsQuery.refetch()
              }}
            >
              <span aria-hidden className="i-ri-refresh-line size-3.5" />
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          ) : (
            <>
              {planState === 'sandbox' && (
                <UpgradeBtn isShort size="s" loc="api-log-deletion-toggle" />
              )}
              {enableBlockedByPlan ? (
                <Tooltip>
                  <TooltipTrigger render={switchControl} />
                  <TooltipContent>
                    {t(($) => $['overview.apiInfo.logDeletion.paidPlanTooltip'], {
                      ns: 'appOverview',
                    })}
                  </TooltipContent>
                </Tooltip>
              ) : (
                switchControl
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
