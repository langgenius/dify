'use client'

import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { AccessPointAvailability } from '@/app/components/base/access-point/status'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { getAccessPointStatus } from '@/app/components/base/access-point/status'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { ServiceApiCardView } from '../shared/service-api-card-view'
import { ServiceApiLogDeletionSetting } from '../shared/service-api-log-deletion-setting'
import { getBuiltInAccessUrls, supportsApiLogDeletion } from '../shared/utils'
import { ApiSecretKeyButton } from './api-secret-key-button'

type ServiceApiAccessPointCardProps = {
  appInfo: AppDetailWithSite
  availability: AccessPointAvailability
  canManage: boolean
  canManageLogDeletion?: boolean
  highlighted?: boolean
}

export function ServiceApiAccessPointCard({
  appInfo,
  availability,
  canManage,
  canManageLogDeletion = false,
  highlighted,
}: ServiceApiAccessPointCardProps) {
  const { t } = useTranslation(['common'])
  const toggleApiMutation = useMutation(
    consoleQuery.apps.byAppId.apiEnable.post.mutationOptions({
      meta: { errorToast: false },
      scope: {
        id: `app-service-api-toggle:${appInfo.id}`,
      },
      onError: (error) => {
        toast.error(
          getErrorMessage(error) ??
            t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      },
    }),
  )
  const { api: apiUrl } = getBuiltInAccessUrls(appInfo)
  const pendingEnabled = toggleApiMutation.variables?.body.enable_api
  const optimisticEnabled =
    toggleApiMutation.isPending && pendingEnabled !== undefined
      ? pendingEnabled
      : appInfo.enable_api
  const running = availability === 'available' && optimisticEnabled
  const status = getAccessPointStatus(availability, running)

  const handleEnabledChange = (enabled: boolean) => {
    if (!canManage) return

    toggleApiMutation.mutate({
      params: {
        app_id: appInfo.id,
      },
      body: {
        enable_api: enabled,
      },
    })
  }

  return (
    <ServiceApiCardView
      apiKeyAction={
        <ApiSecretKeyButton
          appId={appInfo.id}
          canManage={canManage}
          disabled={availability !== 'available'}
        />
      }
      apiUrl={apiUrl}
      appMode={appInfo.mode}
      available={availability === 'available'}
      extraContent={
        canManageLogDeletion && supportsApiLogDeletion(appInfo.mode) ? (
          <ServiceApiLogDeletionSetting appId={appInfo.id} canManage={canManageLogDeletion} />
        ) : undefined
      }
      status={status}
      highlighted={highlighted}
      switchDisabled={!canManage}
      onEnabledChange={availability === 'available' ? handleEnabledChange : undefined}
    />
  )
}
