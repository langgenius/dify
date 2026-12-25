import type { AccessPointAvailability } from '@/app/components/base/access-point/status'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { useMutation, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { CustomizeDialog } from '@/app/components/app/overview/customize'
import { SettingsDialog } from '@/app/components/app/overview/settings'
import { AccessPointCard } from '@/app/components/base/access-point/card'
import { getAccessPointStatus } from '@/app/components/base/access-point/status'
import { AccessPointUrl } from '@/app/components/base/access-point/url'
import AppIcon from '@/app/components/base/app-icon'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { AccessMode, isAccessMode } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { useAccessPointActions } from '../shared/use-access-point-actions'
import { useAccessPointStatusLabel } from '../shared/use-access-point-status-label'
import {
  WebAppAccessControlEntry,
  WebAppAccessControlEntrySkeleton,
} from '../shared/web-app-access-control'
import { EnvironmentAccessControl } from './environment-access-control'
import { getEnvironmentWebAppUrl } from './environment-web-app-utils'

const ACCESS_MODE_ICON_MAP: Record<AccessMode, string> = {
  [AccessMode.ORGANIZATION]: 'i-ri-building-line',
  [AccessMode.SPECIFIC_GROUPS_MEMBERS]: 'i-ri-lock-line',
  [AccessMode.EXTERNAL_MEMBERS]: 'i-ri-verified-badge-line',
  [AccessMode.PUBLIC]: 'i-ri-global-line',
}

type EnvironmentWebAppCardProps = {
  appId: string
  environmentId: string
  canManageAccessPoint: boolean
  highlighted?: boolean
  paused?: boolean
  availability?: AccessPointAvailability
}

export function EnvironmentWebAppCard({
  appId,
  environmentId,
  canManageAccessPoint,
  highlighted,
  paused = false,
  availability = 'available',
}: EnvironmentWebAppCardProps) {
  const { t } = useTranslation([
    'agentV2',
    'app',
    'appOverview',
    'common',
    'deployments',
    'navigation',
  ])
  const { data: appInfo } = useSuspenseQuery(
    consoleQuery.apps.byAppId.get.queryOptions({ input: { params: { app_id: appId } } }),
  )
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const actions = useAccessPointActions(appId, canManageAccessPoint)
  const [showAccess, setShowAccess] = useState(false)
  const [showRegenerate, setShowRegenerate] = useState(false)
  const params = {
    app_id: appId,
    environment_id: environmentId,
  }
  const siteQueryOptions =
    consoleQuery.enterprise.appDeploy.accessService.getEnvironmentSite.queryOptions({
      input: { params },
    })
  const siteQuery = useQuery(siteQueryOptions)
  const site = siteQuery.data
  const siteAccessMode = site?.access_mode
  const apiQuery = useQuery(
    consoleQuery.enterprise.appDeploy.accessService.getEnvironmentApi.queryOptions({
      input: { params },
    }),
  )
  const accessMode = isAccessMode(siteAccessMode) ? siteAccessMode : AccessMode.ORGANIZATION
  const subjectsQueryOptions =
    consoleQuery.enterprise.appDeploy.accessService.getEnvironmentWebAppSubjects.queryOptions({
      input: { params },
    })
  const subjectsQuery = useQuery({
    ...subjectsQueryOptions,
    enabled:
      siteQuery.isSuccess &&
      canManageAccessPoint &&
      (showAccess || accessMode === AccessMode.SPECIFIC_GROUPS_MEMBERS),
  })
  const accessConfigured =
    !subjectsQuery.data ||
    accessMode !== AccessMode.SPECIFIC_GROUPS_MEMBERS ||
    subjectsQuery.data.subjects.length > 0
  const siteMutation = useMutation(
    consoleQuery.enterprise.appDeploy.accessService.updateEnvironmentSite.mutationOptions({
      meta: { errorToast: false },
      scope: {
        id: `environment-web-app-toggle:${appId}:${environmentId}`,
      },
      onError: (error) => {
        toast.error(
          getErrorMessage(error) ??
            t(($) => $['actionMsg.modifiedUnsuccessfully'], { ns: 'common' }),
        )
      },
    }),
  )
  const resetAccessTokenMutation = useMutation(
    consoleQuery.enterprise.appDeploy.accessService.resetEnvironmentSiteAccessToken.mutationOptions(
      {
        meta: { errorToast: false },
        onSuccess: () => {
          setShowRegenerate(false)
          toast.success(t(($) => $['actionMsg.generatedSuccessfully'], { ns: 'common' }))
        },
        onError: (error) => {
          toast.error(
            getErrorMessage(error) ??
              t(($) => $['actionMsg.generatedUnsuccessfully'], { ns: 'common' }),
          )
        },
      },
    ),
  )
  const webAppUrl = getEnvironmentWebAppUrl(site, appInfo?.mode)
  const pendingEnabled = siteMutation.variables?.body.enabled
  const optimisticEnabled =
    siteMutation.isPending && pendingEnabled !== undefined ? pendingEnabled : Boolean(site?.enabled)
  const siteAvailability = siteQuery.isPending
    ? 'loading'
    : siteQuery.isError
      ? 'unavailable'
      : availability
  const available = siteAvailability === 'available'
  const status = getAccessPointStatus(siteAvailability, optimisticEnabled, paused)
  const running = available && optimisticEnabled
  const actionsAvailable = running && !siteMutation.isPending
  const statusLabel = useAccessPointStatusLabel(status)
  const accessLabel =
    accessMode === AccessMode.ORGANIZATION
      ? t(($) => $['accessControlDialog.accessItems.organization'], { ns: 'app' })
      : accessMode === AccessMode.SPECIFIC_GROUPS_MEMBERS
        ? t(($) => $['accessControlDialog.accessItems.specific'], { ns: 'app' })
        : accessMode === AccessMode.EXTERNAL_MEMBERS
          ? t(($) => $['accessControlDialog.accessItems.external'], { ns: 'app' })
          : t(($) => $['accessControlDialog.accessItems.anyone'], { ns: 'app' })
  const handleEnabledChange = (enabled: boolean) => {
    if (!canManageAccessPoint) return

    siteMutation.mutate({
      params,
      body: { enabled },
    })
  }

  const handleRegenerate = () => {
    if (!canManageAccessPoint) return

    resetAccessTokenMutation.mutate({ params })
  }

  return (
    <>
      <AccessPointCard
        title={t(($) => $['agentDetail.access.webApp.title'], { ns: 'agentV2' })}
        description={t(($) => $['studio.accessPoint.webAppDescription'], {
          ns: 'deployments',
        })}
        icon={appInfo ? <AppIcon size="large" icon={appInfo} /> : 'i-ri-robot-2-line'}
        status={status}
        statusLabel={statusLabel}
        highlighted={highlighted}
        switchDisabled={!canManageAccessPoint}
        switchLabel={t(($) => $['overview.appInfo.title'], { ns: 'appOverview' })}
        onEnabledChange={available ? handleEnabledChange : undefined}
        actions={
          <>
            <CustomizeDialog
              appId={appId}
              api_base_url={apiQuery.data?.base_url ?? ''}
              mode={appInfo?.mode}
              disabled={!actionsAvailable || !apiQuery.isSuccess || !canManageAccessPoint}
            />
            <SettingsDialog
              key={appId}
              isChat={false}
              canDeploy
              appInfo={
                appInfo?.site
                  ? { id: appInfo.id, mode: appInfo.mode, site: appInfo.site }
                  : undefined
              }
              disabled={!available || !canManageAccessPoint}
              onSave={actions.saveSiteConfig}
            />
          </>
        }
      >
        <AccessPointUrl
          label={t(($) => $['agentDetail.access.webApp.accessUrl'], { ns: 'agentV2' })}
          value={webAppUrl}
          enabled={running}
          loading={siteAvailability === 'loading'}
          unavailable={siteAvailability === 'unavailable'}
          unavailableLabel={t(($) => $['health.ENVIRONMENT_STATUS_FAILED'], {
            ns: 'deployments',
          })}
          showOpen
          showQrCode
          showRegenerate
          openLabel={t(($) => $['studio.accessPoint.open'], { ns: 'deployments' })}
          openUrl={site?.enabled && !siteMutation.isPending ? webAppUrl : undefined}
          regenerateLabel={t(($) => $['overview.appInfo.regenerate'], {
            ns: 'appOverview',
          })}
          regenerateDisabled={!canManageAccessPoint}
          regenerating={resetAccessTokenMutation.isPending}
          onRegenerate={() => setShowRegenerate(true)}
        />
        {systemFeatures.webapp_auth.enabled &&
          (available ? (
            <WebAppAccessControlEntry
              accessConfigured={accessConfigured}
              accessIcon={ACCESS_MODE_ICON_MAP[accessMode]}
              accessLabel={accessLabel}
              disabled={!canManageAccessPoint}
              onClick={() => setShowAccess(true)}
            />
          ) : (
            <WebAppAccessControlEntrySkeleton loading={siteAvailability === 'loading'} />
          ))}
      </AccessPointCard>

      {showAccess && (
        <EnvironmentAccessControl
          appId={appId}
          environmentId={environmentId}
          accessMode={accessMode}
          canManage={canManageAccessPoint}
          onClose={() => setShowAccess(false)}
          onConfirm={() => setShowAccess(false)}
        />
      )}
      <AlertDialog open={showRegenerate} onOpenChange={setShowRegenerate}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(($) => $['overview.appInfo.regenerate'], { ns: 'appOverview' })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t(($) => $['overview.appInfo.regenerateNotice'], {
                ns: 'appOverview',
              })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              loading={resetAccessTokenMutation.isPending}
              onClick={handleRegenerate}
            >
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
