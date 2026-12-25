import type { AccessPoint } from '@/models/app-access-point'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { SuspensionNotice } from '@/app/components/app/deploy/shared/suspension-notice'
import { useEnvironmentSuspended } from '@/app/components/app/deploy/shared/use-environment-suspended'
import { TextLink } from '@/app/components/base/text-link'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { EnvironmentMcpCard } from './environment-mcp-card'
import { EnvironmentServiceApiCard } from './environment-service-api-card'
import { EnvironmentTriggerCard } from './environment-trigger-card'
import { EnvironmentWebAppCard } from './environment-web-app-card'

type DeployedEnvironmentAccessPointsProps = {
  appId: string
  environmentId: string
  environmentName?: string
  canManageAccessPoint: boolean
  canDeploy?: boolean
  highlightedAccessPoint?: AccessPoint | null
}

export function DeployedEnvironmentAccessPoints({
  appId,
  environmentId,
  environmentName,
  canManageAccessPoint,
  canDeploy = false,
  highlightedAccessPoint,
}: DeployedEnvironmentAccessPointsProps) {
  const { t } = useTranslation(['common', 'deployments'])
  const docLink = useDocLink()
  const { data: appInfo } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const isWorkflowApp = appInfo.mode === 'workflow'
  // Whether the serving version starts from triggers; the MCP card reads the same query.
  const triggerMode = useQuery(
    consoleQuery.enterprise.appDeploy.accessService.getEnvironmentMcpServer.queryOptions({
      input: { params: { app_id: appId, environment_id: environmentId } },
      select: (server) => Boolean(server.trigger_workflow),
    }),
  )
  const availability = !isWorkflowApp
    ? 'available'
    : triggerMode.isPending
      ? 'loading'
      : triggerMode.isError || triggerMode.data
        ? 'unavailable'
        : 'available'
  const paused = useEnvironmentSuspended(appId, environmentId)

  return (
    <div className="flex flex-col gap-3">
      <SuspensionNotice
        appId={appId}
        environmentId={environmentId}
        accessPoint
        canDeploy={canDeploy}
      />
      <div className="grid w-full grid-cols-1 gap-3 xl:grid-cols-2">
        <EnvironmentWebAppCard
          appId={appId}
          environmentId={environmentId}
          canManageAccessPoint={canManageAccessPoint}
          highlighted={highlightedAccessPoint === 'webApp'}
          paused={paused}
          availability={availability}
        />
        <EnvironmentServiceApiCard
          appId={appId}
          environmentId={environmentId}
          canManageAccessPoint={canManageAccessPoint}
          highlighted={highlightedAccessPoint === 'serviceApi'}
          paused={paused}
          availability={availability}
        />
        <EnvironmentMcpCard
          appId={appId}
          environmentId={environmentId}
          canManageAccessPoint={canManageAccessPoint}
          highlighted={highlightedAccessPoint === 'mcp'}
          paused={paused}
        />
        {isWorkflowApp && (
          <EnvironmentTriggerCard
            appId={appId}
            environmentId={environmentId}
            environmentName={environmentName}
            canManageAccessPoint={canManageAccessPoint}
            highlighted={highlightedAccessPoint === 'trigger'}
            paused={paused}
          />
        )}
      </div>

      {triggerMode.isSuccess && triggerMode.data && (
        <div className="mt-2 flex min-h-10 items-center gap-2 rounded-xl bg-background-section-burn px-3 py-2 system-xs-regular text-text-tertiary">
          <span aria-hidden className="i-ri-information-line size-4 shrink-0" />
          <span>
            {t(($) => $['studio.accessPoint.triggerExclusiveNotice'], {
              ns: 'deployments',
            })}{' '}
            <TextLink href={docLink('/use-dify/nodes/start')} target="_blank">
              {t(($) => $['operation.learnMore'], { ns: 'common' })}
            </TextLink>
          </span>
        </div>
      )}
    </div>
  )
}
