'use client'

import type { PluginVersionsResponse } from '@dify/contracts/marketplace'
import type { PluginDetail } from '../../types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery } from '@tanstack/react-query'
import { useCallback, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import PluginAuth from '@/app/components/plugins/plugin-auth/plugin-auth'
import { AuthCategory } from '@/app/components/plugins/plugin-auth/types'
import { OperationMenu } from '@/app/components/plugins/plugin-detail-panel/operation-menu'
import { BUILTIN_TOOLS_ARRAY } from '@/app/components/plugins/readme-panel/constants'
import { useReadmePanelStore } from '@/app/components/plugins/readme-panel/store'
import { getWorkspacePluginIconUrl } from '@/app/components/plugins/utils'
import { selectToolCollections } from '@/app/components/tools/utils/query-select'
import { useGetLanguage } from '@/context/i18n'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { useMarketplace, useMarketplacePluginVersions } from '@/features/marketplace/client'
import { useResolvedTheme } from '@/features/theme/hooks'
import useTimestamp from '@/hooks/use-timestamp'
import { consoleQuery } from '@/service/console'
import { isEarlierThanVersion } from '@/utils/semver'
import Verified from '../../base/badges/verified'
import DeprecationNotice from '../../base/deprecation-notice'
import Icon from '../../card/base/card-icon'
import Description from '../../card/base/description'
import OrgInfo from '../../card/base/org-info'
import Title from '../../card/base/title'
import { PluginUpgradeBadge } from '../../plugin-page/plugin-upgrade-badge'
import useReferenceSetting from '../../plugin-page/use-reference-setting'
import {
  convertUTCDaySecondsToLocalSeconds,
  timeOfDayToDayjs,
} from '../../reference-setting-modal/auto-update-setting/utils'
import { PluginCategoryEnum } from '../../types'
import HeaderModals from './components/header-modals'
import PluginSourceBadge from './components/plugin-source-badge'
import { useDetailHeaderState } from './hooks/use-detail-header-state'
import { usePluginOperations } from './hooks/use-plugin-operations'

type Props = {
  canDeletePlugin?: boolean
  canUpdatePlugin?: boolean
  detail: PluginDetail
  isReadmeView?: boolean
  onHide?: () => void
  onUpdate?: (isDelete?: boolean) => void
}

const DetailHeader = ({
  canDeletePlugin = true,
  canUpdatePlugin = true,
  detail,
  isReadmeView = false,
  onHide,
  onUpdate,
}: Props) => {
  const { t } = useTranslation(['common', 'plugin', 'appLog'])
  const versionMenuLabelId = useId()
  const { formatDate } = useTimestamp()
  const dateFormat = t(($) => $.dateTimeFormat, { ns: 'appLog' }).split(' ')[0]!
  const openReadmePanel = useReadmePanelStore((s) => s.openReadmePanel)
  const { data: timezone } = useQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.timezone ?? undefined,
  })
  const theme = useResolvedTheme()
  const locale = useGetLanguage()
  const currentLocale = useLocale()
  const marketplace = useMarketplace()
  const detailCategory = detail.declaration?.category ?? PluginCategoryEnum.tool
  const { referenceSetting } = useReferenceSetting(detailCategory)

  const {
    source,
    tenant_id,
    version,
    meta,
    plugin_id,
    status,
    deprecated_reason,
    alternative_plugin_id,
  } = detail

  const { author, category, name, label, description, icon, icon_dark, verified, tool } =
    detail.declaration || detail

  const {
    modalStates,
    versionPicker,
    hasNewVersion,
    isAutoUpgradeEnabled,
    autoUpgradeSettings,
    isFromGitHub,
    isFromMarketplace,
  } = useDetailHeaderState(detail)

  const {
    handleUpdate,
    handleUpdatedFromMarketplace,
    handleDelete,
    deleting,
    githubDialog,
    showCheckVersion,
    requiresUpgrade,
  } = usePluginOperations({
    detail,
    modalStates,
    canDeletePlugin,
    canUpdatePlugin,
    onUpdate,
  })

  const canChangeVersion = canUpdatePlugin && isFromMarketplace && !!marketplace && !isReadmeView
  const versionsQuery = useMarketplacePluginVersions(
    plugin_id,
    versionPicker.isShow && canChangeVersion,
  )
  const loadingVersions =
    versionPicker.isShow && (versionsQuery.isPending || autoUpgradeSettings.isPending)

  const isTool = category === PluginCategoryEnum.tool
  const providerBriefInfo = tool?.identity
  const providerKey = `${plugin_id}/${providerBriefInfo?.name}`
  const { data: collectionList = [] } = useQuery(
    consoleQuery.workspaces.current.toolProviders.get.queryOptions({
      input: { query: {} },
      enabled: isTool,
      select: selectToolCollections,
    }),
  )
  const provider = useMemo(() => {
    return collectionList.find((collection) => collection.name === providerKey)
  }, [collectionList, providerKey])

  const canViewReadme =
    !!detail.plugin_unique_identifier && !BUILTIN_TOOLS_ARRAY.includes(detail.id)
  const { auto_upgrade: autoUpgradeInfo } = referenceSetting || {}
  const nextUpdateLabel =
    isAutoUpgradeEnabled && !isReadmeView
      ? t(($) => $['autoUpdate.nextUpdateTime'], {
          ns: 'plugin',
          time: timeOfDayToDayjs(
            convertUTCDaySecondsToLocalSeconds(
              autoUpgradeInfo?.upgrade_time_of_day || 0,
              timezone!,
            ),
          ).format('hh:mm A'),
        })
      : ''
  const handleViewReadme = useCallback(() => {
    openReadmePanel({
      detail,
      presentation: 'drawer',
    })
  }, [detail, openReadmePanel])

  const handleVersionSelect = (item: PluginVersionsResponse['data']['versions'][number]) => {
    const isDowngrade = isEarlierThanVersion(item.version, detail.version)
    versionPicker.setTargetVersion({
      ...item,
      plugin: detail,
      warnAboutAutoUpdate: isDowngrade && isAutoUpgradeEnabled,
    })
    handleUpdate()
  }

  const handleTriggerLatestUpdate = () => {
    if (isFromMarketplace) {
      if (!detail.latest_version || !detail.latest_unique_identifier) return
      versionPicker.setTargetVersion({
        plugin: detail,
        version: detail.latest_version,
        unique_identifier: detail.latest_unique_identifier,
      })
    }
    handleUpdate()
  }

  return (
    <div
      className={cn(
        'shrink-0 border-b border-divider-subtle bg-components-panel-bg p-4 pb-3',
        isReadmeView && 'border-b-0 bg-transparent p-0',
      )}
    >
      {githubDialog && (
        <GitHubInstallDialog handle={githubDialog} onUpdated={handleUpdatedFromMarketplace} />
      )}
      <div className="flex">
        {/* Plugin Icon */}
        <Icon
          src={getWorkspacePluginIconUrl(icon, tenant_id)}
          darkSrc={getWorkspacePluginIconUrl(icon_dark, tenant_id)}
          category={category}
        />

        {/* Plugin Info */}
        <div className="ms-3 w-0 grow">
          {/* Title Row */}
          <div className="flex h-5 items-center">
            <Title title={label[locale]} />
            {verified && !isReadmeView && (
              <Verified
                className="ms-0.5 size-4"
                text={t(($) => $['marketplace.verifiedTip'], { ns: 'plugin' })}
              />
            )}

            {/* Version Picker */}
            <Menu
              open={!!version && versionPicker.isShow && canChangeVersion && !loadingVersions}
              onOpenChange={versionPicker.setIsShow}
            >
              {!!version && (
                <MenuTrigger
                  render={
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={!canChangeVersion}
                      loading={loadingVersions}
                      className="relative mx-1 h-5 overflow-visible rounded-[5px] border border-divider-deep px-1.25 system-xs-medium text-text-tertiary"
                    >
                      {hasNewVersion && (
                        <StatusDot
                          status="error"
                          size="sm"
                          className="absolute -inset-e-0.5 -top-0.5"
                        />
                      )}
                      <span>{isFromGitHub ? (meta?.version ?? version) : version}</span>
                      {canChangeVersion && !loadingVersions && (
                        <span aria-hidden className="i-ri-arrow-left-right-line size-3" />
                      )}
                    </Button>
                  }
                />
              )}
              <MenuContent
                className="max-h-[min(16rem,var(--available-height))]"
                align="start"
                aria-labelledby={versionMenuLabelId}
              >
                <MenuGroup>
                  <MenuGroupLabel id={versionMenuLabelId}>
                    {t(($) => $['detailPanel.switchVersion'], { ns: 'plugin' })}
                  </MenuGroupLabel>
                  {versionsQuery.data && autoUpgradeSettings.data ? (
                    versionsQuery.data.data.versions.map((item) => (
                      <MenuItem
                        key={item.unique_identifier}
                        disabled={version === item.version}
                        onClick={() => handleVersionSelect(item)}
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
                      }}
                    >
                      {t(($) => $['operation.retry'], { ns: 'common' })}
                    </MenuItem>
                  )}
                </MenuGroup>
              </MenuContent>
            </Menu>

            {/* Auto Update Badge */}
            {isAutoUpgradeEnabled && !isReadmeView && (
              <Popover>
                <PopoverTrigger
                  openOnHover
                  aria-label={nextUpdateLabel}
                  className="me-1 inline-flex rounded-[5px]"
                >
                  <Badge size="md">
                    <span
                      aria-hidden="true"
                      className="i-custom-vender-system-auto-update-line size-3"
                    />
                  </Badge>
                </PopoverTrigger>
                <PopoverContent className="px-2.5 py-1.5 system-xs-medium text-text-secondary">
                  {nextUpdateLabel}
                </PopoverContent>
              </Popover>
            )}

            {/* Update Button */}
            {((canUpdatePlugin && hasNewVersion) || showCheckVersion) && (
              <Tooltip>
                <TooltipTrigger
                  render={
                    <Button
                      variant="secondary-accent"
                      size="sm"
                      className="h-5!"
                      onClick={handleTriggerLatestUpdate}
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
          </div>

          {/* Org Info Row */}
          <div className="mb-1 flex h-4 items-center justify-between">
            <div className="mt-0.5 flex items-center">
              <OrgInfo
                packageNameClassName="w-auto"
                orgName={author}
                packageName={name?.includes('/') ? name.split('/').pop() || '' : name}
              />
              {!!source && <PluginSourceBadge source={source} />}
            </div>
          </div>
        </div>

        {/* Action Buttons */}
        {!isReadmeView && (
          <div className="flex gap-1">
            <OperationMenu
              source={source}
              onInfo={modalStates.showPluginInfo}
              onCheckVersion={handleUpdate}
              onRemove={modalStates.showDeleteConfirm}
              onViewReadme={canViewReadme ? handleViewReadme : undefined}
              marketplacePlugin={{ org: author, name }}
              repo={meta?.repo}
              triggerSize="lg"
              showCheckVersion={showCheckVersion}
              requiresUpgrade={requiresUpgrade}
              showRemove={canDeletePlugin}
            />
            <IconButton
              size="lg"
              aria-label={t(($) => $['operation.close'], { ns: 'common' })}
              onClick={onHide}
            >
              <span aria-hidden className="i-ri-close-line size-4" />
            </IconButton>
          </div>
        )}
      </div>

      {/* Deprecation Notice */}
      {isFromMarketplace && (
        <DeprecationNotice
          status={status}
          deprecatedReason={deprecated_reason}
          alternativePluginId={marketplace ? alternative_plugin_id : ''}
          alternativePluginURL={
            marketplace?.page(`/plugins/${alternative_plugin_id}`, {
              language: currentLocale,
              theme,
            }) ?? ''
          }
          className="mt-3"
        />
      )}

      {/* Description */}
      {!isReadmeView && (
        <Description
          className="mt-3 mb-2 h-auto"
          text={description[locale]}
          descriptionLineRows={2}
        />
      )}

      {/* Plugin Auth for Tools */}
      {category === PluginCategoryEnum.tool && !isReadmeView && (
        <PluginAuth
          pluginPayload={{
            provider: provider?.name || '',
            category: AuthCategory.tool,
            providerType: provider?.type,
            detail,
          }}
        />
      )}

      {/* Modals */}
      <HeaderModals
        detail={detail}
        modalStates={modalStates}
        targetVersion={versionPicker.targetVersion}
        onUpdatedFromMarketplace={handleUpdatedFromMarketplace}
        onDelete={handleDelete}
        deleting={deleting}
      />
    </div>
  )
}

export default DetailHeader
