import type { AppPartial } from '@dify/contracts/api/console/apps/types.gen'
import type { ActionItem, AppSearchResult, SearchQueryOptions } from './types'
import type { PermissionContext } from '@/utils/permission'
import { AppTypeIcon } from '@/app/components/app/type-selector'
import AppIcon from '@/app/components/base/app-icon'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'

function getAppPath(app: AppPartial, permissionContext: PermissionContext) {
  return getRedirectionPath(app, permissionContext)
}

const appIcon = (app: AppPartial) => (
  <div className="relative shrink-0">
    <AppIcon size="large" icon={app} />
    <AppTypeIcon
      wrapperClassName="absolute -bottom-0.5 -inset-e-0.5 w-4 h-4 rounded-sm border border-divider-regular outline-solid outline-components-panel-on-panel-item-bg"
      className="size-3"
      type={app.mode}
    />
  </div>
)

function getAppResults(
  apps: AppPartial[],
  permissionContext: PermissionContext,
): AppSearchResult[] {
  return apps.map((app) => ({
    id: app.id,
    title: app.name,
    description: app.description ?? undefined,
    type: 'app' as const,
    path: getAppPath(app, permissionContext),
    icon: appIcon(app),
    data: app,
  }))
}

export const appAction: ActionItem = {
  key: '@app',
  shortcut: '@app',
  title: 'Search Applications',
  description: 'Search and navigate to your applications',
  source: 'remote',
}

export function appSearchQueryOptions(
  searchTerm: string,
  permissionContext: PermissionContext,
  options: SearchQueryOptions = {},
) {
  return consoleQuery.apps.get.queryOptions({
    input: {
      query: {
        page: 1,
        name: searchTerm,
      },
    },
    retry: false,
    ...options,
    select: (response) => getAppResults(response.data, permissionContext),
  })
}
