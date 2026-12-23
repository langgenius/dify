import type { EnvironmentDeployment } from '@dify/contracts/enterprise-app-deploy/types.gen'
import type { OpenDeploymentDialog } from '../types'
import type { DeploymentVersion } from '../utils/version'
import type { OpenPauseDialog, OpenUndeployDialog } from './types'
import type { AccessPoint } from '@/models/app-access-point'
import { RuntimeState } from '@dify/contracts/enterprise-app-deploy/types.gen'
import { memo } from 'react'
import { getAccessPointHref } from '@/app/components/app/access-point/routes'
import { ACCESS_POINT_ORDER } from '@/models/app-access-point'
import { AccessPointIcon } from '../shared/access-point-icon'
import { RuntimeStateIndicator } from '../shared/runtime-state'
import { PausedStateIndicator } from '../shared/suspension-notice'
import { VersionLabel } from '../shared/version-label'
import { ActivityCell } from './activity-cell'
import { EnvironmentRowActions } from './row-actions'

export const EnvironmentRow = memo(
  ({
    appId,
    canViewAccessPoint,
    latestVersion,
    row,
    onOpenDeployment,
    onOpenPause,
    onOpenUndeploy,
  }: {
    appId: string
    canViewAccessPoint: boolean
    latestVersion?: DeploymentVersion
    row: EnvironmentDeployment
    onOpenDeployment: OpenDeploymentDialog
    onOpenPause: OpenPauseDialog
    onOpenUndeploy: OpenUndeployDialog
  }) => {
    const suspendedAt = row.deployment?.suspended_at
    const suspendedBy = row.deployment?.suspended_by
    const runtimeState = row.deployment
      ? row.deployment.runtimeState
      : RuntimeState.RUNTIME_STATE_UNDEPLOYED

    const isAccessPointActive = (accessPoint: AccessPoint) => {
      if (accessPoint === 'webApp') return row.access.enable_site
      if (accessPoint === 'serviceApi') return row.access.enable_api
      if (accessPoint === 'mcp') return row.access.enable_mcp
      return row.access.enable_trigger
    }

    return (
      <tr className="h-14 border-b border-divider-subtle hover:bg-state-base-hover">
        <th scope="row" className="border-b border-divider-subtle ps-3 pe-2 text-start font-normal">
          <div className="flex min-w-0 items-center gap-2.5">
            <span className="flex size-6 shrink-0 items-center justify-center rounded-md border-[0.5px] border-divider-regular bg-components-panel-bg text-text-secondary">
              <span aria-hidden className="i-ri-instance-line size-3.5" />
            </span>
            <span className="min-w-0 system-md-medium wrap-anywhere text-text-secondary">
              {row.environment.display_name}
            </span>
          </div>
        </th>
        <td className="border-b border-divider-subtle ps-3 pe-2">
          <VersionLabel
            version={row.deployment?.current_version}
            versionsBehind={row.deployment?.versions_behind}
          />
        </td>
        <td className="border-b border-divider-subtle px-2">
          <span role="status" aria-atomic="true">
            <span className="sr-only">{row.environment.display_name}: </span>
            {suspendedAt ? (
              <PausedStateIndicator suspendedAt={suspendedAt} suspendedBy={suspendedBy} />
            ) : (
              <RuntimeStateIndicator runtimeState={runtimeState} />
            )}
          </span>
        </td>
        <td className="border-b border-divider-subtle ps-3 pe-2">
          <ActivityCell
            activity={row.deployment?.latest_operation}
            environmentName={row.environment.display_name}
          />
        </td>
        <td className="border-b border-divider-subtle ps-3 pe-2">
          <div className="flex items-center gap-1">
            {ACCESS_POINT_ORDER.map((accessPoint) => (
              <AccessPointIcon
                key={accessPoint}
                accessPoint={accessPoint}
                active={isAccessPointActive(accessPoint)}
                paused={Boolean(suspendedAt)}
                href={
                  canViewAccessPoint
                    ? getAccessPointHref(appId, row.environment.id, accessPoint)
                    : undefined
                }
              />
            ))}
          </div>
        </td>
        <td className="border-b border-divider-subtle ps-3 pe-2">
          <EnvironmentRowActions
            appId={appId}
            latestVersion={latestVersion}
            row={row}
            onOpenDeployment={onOpenDeployment}
            onOpenPause={onOpenPause}
            onOpenUndeploy={onOpenUndeploy}
          />
        </td>
      </tr>
    )
  },
)
EnvironmentRow.displayName = 'EnvironmentRow'
