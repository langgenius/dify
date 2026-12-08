'use client'
import type { Plugin } from '@/app/components/plugins/types'
import { Button } from '@langgenius/dify-ui/button'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { PluginInstallPermissionProvider } from '@/app/components/plugins/install-plugin/components/plugin-install-permission-provider'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import InstallFromMarketplace from '@/app/components/plugins/install-plugin/install-from-marketplace'
import { getDarkIconUrl } from '@/app/components/plugins/marketplace/plugin-identity-icon/asset-url'
import BlockIcon from '../../block-icon'
import { BlockEnum } from '../../types'

type UninstalledItemProps = {
  payload: Plugin
}

function UninstalledItem({ payload }: UninstalledItemProps) {
  const { t } = useTranslation(['plugin'])
  const locale = useLocale()

  const getLocalizedText = (obj: Record<string, string> | undefined) =>
    obj?.[locale] || obj?.['en-US'] || obj?.en_US || ''
  const [isShowInstallModal, setIsShowInstallModal] = useState(false)
  const hideInstallModal = useCallback(() => setIsShowInstallModal(false), [])
  const { canInstallPlugin, currentDifyVersion } = useWorkspacePluginInstallPermission()

  return (
    <div className="flex h-8 items-center rounded-lg ps-3 pe-2 hover:bg-state-base-hover">
      <BlockIcon
        className="shrink-0"
        type={BlockEnum.Tool}
        toolIcon={payload.icon}
        toolIconDark={getDarkIconUrl(payload.icon, payload.icon_dark)}
      />
      <div className="ms-2 flex w-0 grow items-center">
        <div className="flex w-0 grow items-center gap-x-2">
          <span className="truncate system-sm-regular text-text-primary">
            {getLocalizedText(payload.label)}
          </span>
          <span className="system-xs-regular text-text-quaternary">{payload.org}</span>
        </div>
        {canInstallPlugin && (
          <Button
            variant="ghost"
            size="small"
            className="h-6 px-1.5 text-components-button-secondary-accent-text focus-visible:-outline-offset-2"
            onClick={() => setIsShowInstallModal(true)}
          >
            {t(($) => $.installAction, { ns: 'plugin' })}
          </Button>
        )}
        {canInstallPlugin && (
          <PluginInstallPermissionProvider
            canInstallPlugin={canInstallPlugin}
            currentDifyVersion={currentDifyVersion}
          >
            <InstallFromMarketplace
              open={isShowInstallModal}
              uniqueIdentifier={payload.latest_package_identifier}
              manifest={payload}
              onSuccess={hideInstallModal}
              onClose={hideInstallModal}
            />
          </PluginInstallPermissionProvider>
        )}
      </div>
    </div>
  )
}
export default memo(UninstalledItem)
