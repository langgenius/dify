import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Tabs, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { useSuspenseQueries, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { parseAsString, parseAsStringLiteral, useQueryStates } from 'nuqs'
import { useTranslation } from 'react-i18next'
import { supportsAppDeploy } from '@/app/components/apps/app-type'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { AccessControlEntry } from '@/features/network-access/app-binding'
import { appDeployEnabledAtom } from '@/features/system-features/state'
import { ACCESS_POINT_ORDER } from '@/models/app-access-point'
import { consoleQuery } from '@/service/console'
import { getAppACLCapabilities } from '@/utils/permission'
import { BuiltInAccessPoints } from './built-in-access-points'
import { DeployedEnvironmentAccessPoints } from './deployed-environment-access-points'
import {
  AccessPointStateBoundary,
  BUILT_IN_ENVIRONMENT_ID,
  inUseAppEnvironmentsAtom,
} from './state'

const environmentQueryState = parseAsString
  .withDefault(BUILT_IN_ENVIRONMENT_ID)
  .withOptions({ clearOnDefault: true })
const accessPointQueryState = parseAsStringLiteral(ACCESS_POINT_ORDER)
const accessPointQueryStates = {
  environment: environmentQueryState,
  accessPoint: accessPointQueryState,
}

type AccessPointProps = {
  appId: string
}

type AccessPointContentProps = AccessPointProps & {
  canViewLayout: boolean
  canDeploy: boolean
  canManageAccessPoint: boolean
  canReleaseAndVersion: boolean
  showEnvironmentTabs: boolean
}

function AccessPointContent({
  appId,
  canViewLayout,
  canDeploy,
  canManageAccessPoint,
  canReleaseAndVersion,
  showEnvironmentTabs,
}: AccessPointContentProps) {
  const { t } = useTranslation(['common', 'deployments', 'workflow'])
  const { data: appInfo } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const environments = useAtomValue(inUseAppEnvironmentsAtom)
  const [queryStates, setQueryStates] = useQueryStates(accessPointQueryStates)
  const { accessPoint: highlightedAccessPoint, environment } = queryStates
  const selectedEnvironment =
    showEnvironmentTabs &&
    (environment === BUILT_IN_ENVIRONMENT_ID ||
      environments.some((candidate) => candidate.id === environment))
      ? environment
      : BUILT_IN_ENVIRONMENT_ID
  const selectedHighlightedAccessPoint =
    environment === selectedEnvironment ? highlightedAccessPoint : null
  const selectedEnvironmentName =
    selectedEnvironment === BUILT_IN_ENVIRONMENT_ID
      ? showEnvironmentTabs
        ? t(($) => $['nodes.common.memories.builtIn'], { ns: 'workflow' })
        : undefined
      : environments.find((candidate) => candidate.id === selectedEnvironment)?.display_name

  const accessPoints = (
    <ScrollArea className="min-h-0 flex-1 overflow-hidden">
      <ScrollAreaViewport
        {...(!showEnvironmentTabs && { 'aria-labelledby': 'access-point-title', role: 'region' })}
        className="overscroll-contain"
        data-environment={selectedEnvironment}
        style={{ overflowX: 'hidden' }}
      >
        <ScrollAreaContent
          className="min-h-full w-full max-w-full px-6 py-2"
          style={{ minWidth: 0 }}
        >
          {selectedEnvironment === BUILT_IN_ENVIRONMENT_ID ? (
            <BuiltInAccessPoints
              appId={appId}
              canViewLayout={canViewLayout}
              canDeploy={canDeploy}
              canManageAccessPoint={canManageAccessPoint}
              canReleaseAndVersion={canReleaseAndVersion}
              environmentName={selectedEnvironmentName}
              highlightedAccessPoint={selectedHighlightedAccessPoint}
              showEnvironmentTabs={showEnvironmentTabs}
            />
          ) : (
            <DeployedEnvironmentAccessPoints
              appId={appId}
              environmentId={selectedEnvironment}
              environmentName={selectedEnvironmentName}
              canDeploy={canDeploy}
              canManageAccessPoint={canManageAccessPoint}
              highlightedAccessPoint={selectedHighlightedAccessPoint}
            />
          )}
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </ScrollArea>
  )

  return (
    <Tabs
      value={selectedEnvironment}
      onValueChange={(environment) => void setQueryStates({ accessPoint: null, environment })}
      className="flex h-full min-h-0 flex-col bg-components-panel-bg"
    >
      <header className="flex shrink-0 flex-col gap-3 px-6 pt-3 pb-2">
        <div className="flex flex-col gap-0.5">
          <div className="flex min-h-8 items-center justify-between gap-3">
            <h1 id="access-point-title" className="title-xl-semi-bold text-text-primary">
              {t(($) => $['appMenus.accessPoint'], { ns: 'common' })}
            </h1>
            {appInfo && (
              <AccessControlEntry
                appId={appId}
                appMode={appInfo.mode}
                isPublished={Boolean(
                  appInfo &&
                  (appInfo.mode === 'workflow' || appInfo.mode === 'advanced-chat'
                    ? appInfo.workflow?.id
                    : appInfo.model_config),
                )}
                appIcon={appInfo}
                canEditBinding={canManageAccessPoint}
              />
            )}
          </div>
          <p className="system-xs-regular text-text-tertiary">
            {t(($) => $['studio.accessPoint.description'], { ns: 'deployments' })}
          </p>
        </div>
        {showEnvironmentTabs && (
          <TabsList
            activateOnFocus={false}
            aria-label={t(($) => $['studio.environments'], { ns: 'deployments' })}
            className="-m-0.5 scroll-p-0.5 gap-1 overflow-x-auto p-0.5"
          >
            <TabsTab
              value={BUILT_IN_ENVIRONMENT_ID}
              className="h-8 shrink-0 rounded-lg border-b-0 px-2.5 py-0 system-sm-medium data-active:bg-state-base-active data-active:system-sm-semibold data-active:text-text-secondary"
            >
              {t(($) => $['nodes.common.memories.builtIn'], { ns: 'workflow' })}
            </TabsTab>
            {environments.map((environment) => (
              <TabsTab
                key={environment.id}
                value={environment.id}
                className="h-8 shrink-0 rounded-lg border-b-0 px-2.5 py-0 system-sm-medium data-active:bg-state-base-active data-active:system-sm-semibold data-active:text-text-secondary"
              >
                {environment.display_name}
              </TabsTab>
            ))}
          </TabsList>
        )}
      </header>

      {showEnvironmentTabs ? (
        <TabsPanel
          value={selectedEnvironment}
          tabIndex={-1}
          className="flex min-h-0 flex-1 flex-col"
        >
          {accessPoints}
        </TabsPanel>
      ) : (
        accessPoints
      )}
    </Tabs>
  )
}

export default function AccessPoint({ appId }: AccessPointProps) {
  const [{ data: appDetail }, { data: userProfile }] = useSuspenseQueries({
    queries: [
      consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
      userProfileQueryOptions(),
    ],
  })
  const appDeployEnabled = useAtomValue(appDeployEnabledAtom)
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const capabilities = getAppACLCapabilities(appDetail?.permission_keys, {
    currentUserId: userProfile.profile.id,
    resourceMaintainer: appDetail?.maintainer,
    workspacePermissionKeys,
  })
  const supportsEnvironments = supportsAppDeploy(appDetail.mode, appDeployEnabled)
  const showEnvironmentTabs = supportsEnvironments && capabilities.canViewAccessPoint

  return (
    <AccessPointStateBoundary appId={appId} environmentQueryEnabled={showEnvironmentTabs}>
      <AccessPointContent
        appId={appId}
        canViewLayout={capabilities.canViewLayout}
        canDeploy={supportsEnvironments && capabilities.canDeploy}
        canManageAccessPoint={capabilities.canManageAccessPoint}
        canReleaseAndVersion={capabilities.canReleaseAndVersion}
        showEnvironmentTabs={showEnvironmentTabs}
      />
    </AccessPointStateBoundary>
  )
}
