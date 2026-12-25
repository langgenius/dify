import type { AccessPointAvailability } from '@/app/components/base/access-point/status'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { getAccessPointStatus } from '@/app/components/base/access-point/status'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { ServiceApiCardView } from '../shared/service-api-card-view'
import { EnvironmentApiKeyButton } from './environment-api-key-button'

type EnvironmentServiceApiCardProps = {
  appId: string
  environmentId: string
  canManageAccessPoint: boolean
  highlighted?: boolean
  paused?: boolean
  availability?: AccessPointAvailability
}

export function EnvironmentServiceApiCard({
  appId,
  environmentId,
  canManageAccessPoint,
  highlighted,
  paused = false,
  availability = 'available',
}: EnvironmentServiceApiCardProps) {
  const { t } = useTranslation(['common'])
  const { data: appMode } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: appId } },
      select: (appDetail) => appDetail.mode,
    }),
  )
  const params = {
    app_id: appId,
    environment_id: environmentId,
  }
  const apiQueryOptions =
    consoleQuery.enterprise.appDeploy.accessService.getEnvironmentApi.queryOptions({
      input: { params },
    })
  const apiQuery = useQuery(apiQueryOptions)
  const api = apiQuery.data
  const apiMutation = useMutation(
    consoleQuery.enterprise.appDeploy.accessService.updateEnvironmentApi.mutationOptions({
      meta: { errorToast: false },
      scope: {
        id: `environment-service-api-toggle:${appId}:${environmentId}`,
      },
      onError: (error) => {
        toast.error(
          getErrorMessage(error) ??
            t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      },
    }),
  )
  const pendingEnabled = apiMutation.variables?.body.enabled
  const optimisticEnabled =
    apiMutation.isPending && pendingEnabled !== undefined ? pendingEnabled : Boolean(api?.enabled)
  const apiAvailability = apiQuery.isPending
    ? 'loading'
    : apiQuery.isError
      ? 'unavailable'
      : availability
  const available = apiAvailability === 'available'
  const status = getAccessPointStatus(apiAvailability, optimisticEnabled, paused)

  const handleEnabledChange = (enabled: boolean) => {
    if (!canManageAccessPoint) return

    apiMutation.mutate({
      params,
      body: { enabled },
    })
  }

  return (
    <ServiceApiCardView
      apiKeyAction={
        <EnvironmentApiKeyButton
          appId={appId}
          environmentId={environmentId}
          apiKeyCount={api?.api_key_count}
          canManage={canManageAccessPoint}
          disabled={!available}
        />
      }
      apiUrl={api?.base_url ?? ''}
      appMode={appMode}
      available={available}
      status={status}
      highlighted={highlighted}
      switchDisabled={!canManageAccessPoint}
      onEnabledChange={available ? handleEnabledChange : undefined}
    />
  )
}
