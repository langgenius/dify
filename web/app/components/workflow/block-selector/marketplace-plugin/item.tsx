'use client'
import type { Plugin } from '@/app/components/plugins/types'
import type { MarketplaceLinks } from '@/features/marketplace/links'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { memo, useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PluginInstallPermissionProvider } from '@/app/components/plugins/install-plugin/components/plugin-install-permission-provider'
import useWorkspacePluginInstallPermission from '@/app/components/plugins/install-plugin/hooks/use-workspace-plugin-install-permission'
import InstallFromMarketplace from '@/app/components/plugins/install-plugin/install-from-marketplace'
import PluginIdentityIcon from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { getDarkIconUrl } from '@/app/components/plugins/marketplace/plugin-identity-icon/asset-url'
import { useGetLanguage } from '@/context/i18n'
import { formatNumber } from '@/utils/format'
import Action from './action'

type Props = {
  marketplace: MarketplaceLinks
  payload: Plugin
}

function Item({ marketplace, payload }: Props) {
  const { t } = useTranslation(['plugin'])
  const [open, setOpen] = useState(false)
  const language = useGetLanguage()
  const getLocalizedText = (obj: Record<string, string> | undefined) =>
    obj?.[language] || obj?.['en-US'] || obj?.en_US || ''
  const [isShowInstallModal, setIsShowInstallModal] = useState(false)
  const hideInstallModal = useCallback(() => setIsShowInstallModal(false), [])
  const { canInstallPlugin, currentDifyVersion } = useWorkspacePluginInstallPermission()

  return (
    <div className="group/plugin flex rounded-lg py-1 ps-3 pe-1 select-none hover:bg-state-base-hover">
      <PluginIdentityIcon
        size={24}
        src={payload.icon}
        darkSrc={getDarkIconUrl(payload.icon, payload.icon_dark)}
        category={payload.type === 'bundle' ? 'bundle' : payload.category}
      />
      <div className="ms-2 flex w-0 grow">
        <div className="w-0 grow">
          <div className="h-4 truncate system-sm-medium leading-4 text-text-primary">
            {getLocalizedText(payload.label)}
          </div>
          <div className="h-5 truncate system-xs-regular leading-5 text-text-tertiary">
            {getLocalizedText(payload.brief)}
          </div>
          <div className="flex space-x-1 system-xs-regular text-text-tertiary">
            <div>{payload.org}</div>
            <div>·</div>
            <div>
              {t(($) => $.install, { ns: 'plugin', num: formatNumber(payload.install_count || 0) })}
            </div>
          </div>
        </div>
        <div
          className={cn(
            'flex h-4 items-center space-x-1 system-xs-medium text-components-button-secondary-accent-text opacity-0',
            open
              ? 'pointer-events-auto opacity-100'
              : 'pointer-events-none group-focus-within/plugin:pointer-events-auto group-focus-within/plugin:opacity-100 group-hover/plugin:pointer-events-auto group-hover/plugin:opacity-100 [@media(hover:none)]:pointer-events-auto [@media(hover:none)]:opacity-100',
          )}
        >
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
          <Action
            marketplace={marketplace}
            open={open}
            onOpenChange={setOpen}
            author={payload.org}
            name={payload.name}
            version={payload.latest_version}
          />
        </div>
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

export default memo(Item)
