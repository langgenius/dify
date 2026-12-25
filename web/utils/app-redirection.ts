import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { PermissionContext, PermissionResource } from './permission'
import { getAppACLCapabilities } from './permission'

export type AppRedirectionTarget = PermissionResource & {
  id: string
  mode: AppPartial['mode']
  bound_agent_id?: string | null
}

export const getRedirectionPath = (app: AppRedirectionTarget, context: PermissionContext) => {
  if (app.mode === 'agent')
    return app.bound_agent_id ? `/agents/${app.bound_agent_id}/configure` : '/agents'

  const appACLCapabilities = getAppACLCapabilities(app, context)
  const isWorkflowApp = app.mode === 'workflow' || app.mode === 'advanced-chat'

  if (appACLCapabilities.canAccessLayout) {
    if (isWorkflowApp) return `/app/${app.id}/workflow`
    else return `/app/${app.id}/configuration`
  }

  if (appACLCapabilities.canMonitor) return `/app/${app.id}/overview`

  if (appACLCapabilities.canAccessLogAndAnnotation) return `/app/${app.id}/logs`

  if (appACLCapabilities.canAccessConfig) return `/app/${app.id}/access-config`

  if (isWorkflowApp && appACLCapabilities.canDeploy) return `/app/${app.id}/deploy`

  if (appACLCapabilities.canViewAccessPoint) return `/app/${app.id}/access-point`

  return '/apps'
}
