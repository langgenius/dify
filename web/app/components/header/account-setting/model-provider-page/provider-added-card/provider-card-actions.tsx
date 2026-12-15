import type { PluginVersionsResponse } from '@dify/contracts/marketplace'
import type { ModelProviderPluginSummary } from '../index'
import type { PluginDetail } from '@/app/components/plugins/types'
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
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import { OperationMenu } from '@/app/components/plugins/plugin-detail-panel/operation-menu'
import PluginInfoContent from '@/app/components/plugins/plugin-page/plugin-info'
import { PluginUpgradeBadge } from '@/app/components/plugins/plugin-page/plugin-upgrade-badge'
import { usePluginSettingsAccess } from '@/app/components/plugins/plugin-page/use-reference-setting'
import { PluginCategoryEnum, PluginSource } from '@/app/components/plugins/types'
import { beginGitHubPluginIntent } from '@/app/components/plugins/update-plugin/check-github-update'
import MarketplaceUpdateDialog from '@/app/components/plugins/update-plugin/from-market-place'
import { useGitHubPluginUpdate } from '@/app/components/plugins/update-plugin/use-github-plugin-update'
import { reportRequestError } from '@/app/query-error-toast'
import {
  invalidateMarketplacePluginLists,
  useMarketplace,
  useMarketplacePluginVersions,
} from '@/features/marketplace/client'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { normalizeInstalledPluginDetail } from '@/service/use-plugins'
import { isEarlierThanVersion } from '@/utils/semver'

type Props =
  | {
      summary: ModelProviderPluginSummary
      providerLabel: string
      onUpdate?: () => void | Promise<void>
      detail?: never
    }
  | {
      detail: PluginDetail
      onUpdate?: () => void | Promise<void>
      summary?: never
      providerLabel?: never
    }

const pluginSourceMap: Record<ModelProviderPluginSummary['source'], PluginSource> = {
  github: PluginSource.github,
  marketplace: PluginSource.marketplace,
  package: PluginSource.local,
  remote: PluginSource.debugging,
}

type UpdateSession = {
  detail: PluginDetail
  target: Pick<
    PluginVersionsResponse['data']['versions'][number],
    'version' | 'unique_identifier'
  > & { warnAboutAutoUpdate: boolean }
}

function ProviderCardActions(props: Props) {
  const { t } = useTranslation(['appDebug', 'common', 'plugin', 'appLog'])
  const versionMenuLabelId = useId()
  const { formatDate } = useTimestamp()
  const dateFormat = t(($) => $.dateTimeFormat, { ns: 'appLog' }).split(' ')[0]!
  const queryClient = useQueryClient()
  const { canDeletePlugin, canUpdatePlugin } = usePluginSettingsAccess()
  const locale = useLocale()
  const { onUpdate } = props
  const pluginID = props.detail ? props.detail.plugin_id : props.summary.plugin_id
  const source = props.detail ? props.detail.source : pluginSourceMap[props.summary.source]
  const version = props.detail?.version ?? props.summary?.version
  const latestVersion = props.detail?.latest_version ?? props.summary?.latestVersion
  const latestIdentifier =
    props.detail?.latest_unique_identifier ?? props.summary?.latestUniqueIdentifier
  const isFromMarketplace = source === PluginSource.marketplace
  const isFromGitHub = source === PluginSource.github
  const { githubDialog, checkUpdate, showCheckVersion, requiresUpgrade } = useGitHubPluginUpdate(
    canUpdatePlugin && isFromGitHub,
  )
  const hasNewVersion = isFromMarketplace && !!latestVersion && latestVersion !== version
  const category = props.detail?.declaration.category ?? PluginCategoryEnum.model
  const autoUpgradeSettings = useQuery(
    consoleQuery.workspaces.current.plugin.autoUpgrade.fetch.get.queryOptions({
      input: { query: { category } },
    }),
  )
  const marketplace = useMarketplace()
  const canChangeVersion = canUpdatePlugin && isFromMarketplace && marketplace !== null
  const policy = autoUpgradeSettings.data?.auto_upgrade
  const autoUpgradeEnabled =
    marketplace !== null &&
    policy &&
    policy.strategy_setting !== 'disabled' &&
    (policy.upgrade_mode === 'all' ||
      (policy.upgrade_mode === 'partial' && policy.include_plugins.includes(pluginID)) ||
      (policy.upgrade_mode === 'exclude' && !policy.exclude_plugins.includes(pluginID)))
  const [organization, pluginName] = pluginID.split('/')
  const [versionMenuRequested, setVersionMenuRequested] = useState(false)
  const [info, setInfo] = useState<PluginDetail>()
  const [infoOpen, setInfoOpen] = useState(false)
  const [update, setUpdate] = useState<UpdateSession>()
  const [updateOpen, setUpdateOpen] = useState(false)
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)
  const detailQuery = useQuery(
    consoleQuery.workspaces.current.plugin.list.installations.ids.post.queryOptions({
      input: { body: { plugin_ids: [pluginID] } },
      enabled: versionMenuRequested && canChangeVersion && !props.detail,
      retry: false,
      select: (response) =>
        response.plugins[0] ? normalizeInstalledPluginDetail(response.plugins[0]) : undefined,
    }),
  )
  const versionsQuery = useMarketplacePluginVersions(
    pluginID,
    versionMenuRequested && canChangeVersion,
  )
  const detail = props.detail ?? detailQuery.data
  const loadingVersions =
    versionMenuRequested &&
    canChangeVersion &&
    (versionsQuery.isPending ||
      (!props.detail && detailQuery.isPending) ||
      autoUpgradeSettings.isPending)
  const versionMenuOpen = versionMenuRequested && canChangeVersion && !loadingVersions

  const handlePluginChanged = async () => {
    await Promise.all([
      invalidateQueryKeys(queryClient, [
        consoleQuery.workspaces.current.modelProviders.summary.get.key(),
        consoleQuery.workspaces.current.plugin.installedIds.get.key(),
        consoleQuery.workspaces.current.plugin.list.installations.ids.post.key(),
        consoleQuery.workspaces.current.plugin.list.latestVersions.post.key(),
        consoleQuery.workspaces.current.modelProviders.get.key(),
      ]),
      invalidateMarketplacePluginLists(queryClient),
    ])
    await onUpdate?.()
  }

  const loadDetail = async () => {
    if (props.detail) return props.detail
    const response = await queryClient.query(
      consoleQuery.workspaces.current.plugin.list.installations.ids.post.queryOptions({
        input: { body: { plugin_ids: [pluginID] } },
        meta: { errorToast: false },
      }),
    )
    return response.plugins[0] ? normalizeInstalledPluginDetail(response.plugins[0]) : undefined
  }

  const handleInfo = async () => {
    try {
      const loaded = await loadDetail()
      if (loaded) {
        setInfo(loaded)
        setInfoOpen(true)
      }
    } catch (error) {
      reportRequestError(error)
    }
  }
  const handleUpdate = async () => {
    if (!canUpdatePlugin) return
    try {
      if (isFromGitHub) {
        await checkUpdate(loadDetail)
        return
      }
      const isCurrent = beginGitHubPluginIntent(queryClient)
      const loaded = await loadDetail()
      if (!loaded || !isCurrent()) return
      if (latestVersion && latestIdentifier) {
        setUpdate({
          detail: loaded,
          target: {
            version: latestVersion,
            unique_identifier: latestIdentifier,
            warnAboutAutoUpdate: false,
          },
        })
        setUpdateOpen(true)
      }
    } catch (error) {
      reportRequestError(error)
    }
  }
  const remove = useMutation(
    consoleQuery.workspaces.current.plugin.uninstall.post.mutationOptions({
      onSuccess: async (response) => {
        if (!response.success) return
        await handlePluginChanged()
        setShowDeleteConfirm(false)
      },
    }),
  )

  return (
    <>
      {githubDialog && (
        <GitHubInstallDialog handle={githubDialog} onUpdated={handlePluginChanged} />
      )}
      <Menu open={!!version && versionMenuOpen} onOpenChange={setVersionMenuRequested}>
        {!!version &&
          (canChangeVersion ? (
            <MenuTrigger
              render={
                <Button
                  variant="ghost"
                  size="small"
                  loading={loadingVersions}
                  className="relative h-5 overflow-visible rounded-[5px] border border-divider-deep px-1.25 system-xs-medium text-text-tertiary"
                >
                  {hasNewVersion && (
                    <StatusDot
                      status="error"
                      size="small"
                      className="absolute -inset-e-0.5 -top-0.5"
                    />
                  )}
                  <span>{version}</span>
                  {!loadingVersions && (
                    <span aria-hidden className="i-ri-arrow-left-right-line size-3" />
                  )}
                </Button>
              }
            />
          ) : (
            <span className="relative inline-flex shrink-0">
              <Badge size="md">{version}</Badge>
              {hasNewVersion && (
                <StatusDot status="error" size="small" className="absolute -inset-e-0.5 -top-0.5" />
              )}
            </span>
          ))}
        <MenuContent
          className="max-h-[min(16rem,var(--available-height))]"
          align="start"
          aria-labelledby={versionMenuLabelId}
        >
          <MenuGroup>
            <MenuGroupLabel id={versionMenuLabelId}>
              {t(($) => $['detailPanel.switchVersion'], { ns: 'plugin' })}
            </MenuGroupLabel>
            {version && versionsQuery.data && detail && autoUpgradeSettings.data ? (
              versionsQuery.data.data.versions.map((item) => (
                <MenuItem
                  key={item.unique_identifier}
                  disabled={version === item.version}
                  onClick={() => {
                    setUpdate({
                      detail,
                      target: {
                        version: item.version,
                        unique_identifier: item.unique_identifier,
                        warnAboutAutoUpdate:
                          !!autoUpgradeEnabled && isEarlierThanVersion(item.version, version),
                      },
                    })
                    setUpdateOpen(true)
                  }}
                >
                  <span>{item.version}</span>
                  {version === item.version && <Badge>CURRENT</Badge>}
                  <span className="ms-auto text-text-tertiary">
                    {formatDate(item.created_at, dateFormat)}
                  </span>
                </MenuItem>
              ))
            ) : (
              <MenuItem
                closeOnClick={false}
                onClick={() => {
                  if (versionsQuery.isError) void versionsQuery.refetch()
                  if (autoUpgradeSettings.isError) void autoUpgradeSettings.refetch()
                  if (!detail) void detailQuery.refetch()
                }}
              >
                {t(($) => $['operation.retry'], { ns: 'common' })}
              </MenuItem>
            )}
          </MenuGroup>
        </MenuContent>
      </Menu>
      {source === PluginSource.debugging && (
        <Badge tone="warning" size="xs">
          {t(($) => $['operation.debugConfig'], { ns: 'appDebug' })}
        </Badge>
      )}
      {((canUpdatePlugin && hasNewVersion) || showCheckVersion) && (
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                variant="secondary-accent"
                size="small"
                className="h-5"
                loading={detailQuery.isFetching && !versionMenuRequested}
                onClick={handleUpdate}
              >
                {t(($) => $['detailPanel.operation.update'], { ns: 'plugin' })}
                {requiresUpgrade && <PluginUpgradeBadge />}
              </Button>
            }
          />
          <TooltipContent>
            {requiresUpgrade
              ? t(($) => $['compliance.sandboxUpgradeTooltip'], { ns: 'common' })
              : t(($) => $['detailPanel.operation.updateTooltip'], { ns: 'plugin' })}
          </TooltipContent>
        </Tooltip>
      )}
      <OperationMenu
        source={source}
        onInfo={handleInfo}
        onCheckVersion={handleUpdate}
        onRemove={() => setShowDeleteConfirm(true)}
        marketplacePlugin={
          organization && pluginName
            ? {
                org: props.detail?.declaration.author ?? organization,
                name: props.detail?.declaration.name ?? pluginName,
              }
            : undefined
        }
        repo={detail?.meta?.repo}
        align="start"
        destructiveRemove
        showCheckVersion={showCheckVersion}
        requiresUpgrade={requiresUpgrade}
        showRemove={canDeletePlugin}
      />
      <AlertDialog
        open={showDeleteConfirm}
        onOpenChange={(open, details) => {
          if (!open && remove.isPending) details.cancel()
          else setShowDeleteConfirm(open)
        }}
      >
        <AlertDialogContent backdropProps={{ forceRender: true }}>
          <AlertDialogHeader>
            <AlertDialogTitle>{t(($) => $['action.delete'], { ns: 'plugin' })}</AlertDialogTitle>
            <AlertDialogDescription>
              {t(($) => $['action.deleteContentLeft'], { ns: 'plugin' })}
              <span className="system-md-semibold text-text-secondary">
                {props.providerLabel ?? props.detail?.declaration.label[locale]}
              </span>
              {t(($) => $['action.deleteContentRight'], { ns: 'plugin' })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={remove.isPending}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              loading={remove.isPending}
              disabled={!canDeletePlugin}
              onClick={() =>
                remove.mutate({
                  body: {
                    plugin_installation_id: props.detail
                      ? props.detail.id
                      : props.summary.installation_id,
                    preserve_credentials: false,
                  },
                })
              }
            >
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <Dialog open={infoOpen} onOpenChange={setInfoOpen}>
        <DialogContent className="w-120">
          {info && (
            <PluginInfoContent
              repository={info.meta?.repo}
              release={info.version}
              packageName={info.meta?.package}
            />
          )}
        </DialogContent>
      </Dialog>
      {update && (
        <MarketplaceUpdateDialog
          open={updateOpen}
          onClose={() => setUpdateOpen(false)}
          pluginId={update.detail.plugin_id}
          payload={{
            category: update.detail.declaration.category,
            originalPackageInfo: {
              id: update.detail.plugin_unique_identifier,
              payload: update.detail.declaration,
            },
            targetPackageInfo: {
              id: update.target.unique_identifier,
              version: update.target.version,
            },
          }}
          warnAboutAutoUpdate={update.target.warnAboutAutoUpdate}
          onRefresh={handlePluginChanged}
        />
      )}
    </>
  )
}

export default ProviderCardActions
