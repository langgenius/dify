import type { Plugin } from '@/app/components/plugins/types'
import { useRefWithInit } from '@langgenius/dify-ui/use-ref-with-init'
import { useEffect, useState } from 'react'
import { useLocale, useTranslation } from '#i18n'
import useCheckInstalled from '@/app/components/plugins/install-plugin/hooks/use-check-installed'
import { useOptionalPluginInstallPermission } from '@/app/components/plugins/install-plugin/hooks/use-plugin-install-permission'
import { marketplaceLinks } from '@/features/marketplace/links'
import { useResolvedTheme } from '@/features/theme/hooks'
import { MarketplaceDetailDialogSurface, MarketplaceDetailFrame } from './frame'
import { useSilentMarketplaceInstall } from './use-silent-install'

const MARKETPLACE_INSTALL_MESSAGE_TYPE = 'dify-marketplace:install-plugin'
const MARKETPLACE_INSTALL_STATUS_MESSAGE_TYPE = 'dify-marketplace:install-plugin-status'
const SILENT_INSTALL_TIMEOUT_MS = 5 * 60 * 1000

const isInstallRequest = (data: unknown, pluginUniqueIdentifier: string) => {
  return (
    typeof data === 'object' &&
    data !== null &&
    'type' in data &&
    'pluginUniqueIdentifier' in data &&
    data.type === MARKETPLACE_INSTALL_MESSAGE_TYPE &&
    data.pluginUniqueIdentifier === pluginUniqueIdentifier
  )
}

function PluginDetail({ isInstalled, plugin }: { isInstalled: boolean; plugin: Plugin }) {
  const { t } = useTranslation(['plugin'])
  const locale = useLocale()
  const { canInstallPlugin } = useOptionalPluginInstallPermission()
  const theme = useResolvedTheme()
  // Installing from the dialog must not reload the document that reports the result.
  const [isInstalledAtOpen] = useState(isInstalled)
  const { install } = useSilentMarketplaceInstall()
  const timeoutIdsRef = useRefWithInit(() => new Set<number>())

  useEffect(
    () => () => {
      timeoutIdsRef.current.forEach((id) => window.clearTimeout(id))
      timeoutIdsRef.current.clear()
    },
    [timeoutIdsRef],
  )

  const handleMessage = (data: unknown, reply: (payload: unknown) => void) => {
    if (!isInstallRequest(data, plugin.latest_package_identifier)) return

    const uniqueIdentifier = plugin.latest_package_identifier
    if (!canInstallPlugin) {
      reply({
        type: MARKETPLACE_INSTALL_STATUS_MESSAGE_TYPE,
        pluginUniqueIdentifier: uniqueIdentifier,
        status: 'failed',
      })
      return
    }

    let settled = false
    const settle = (payload: Record<string, unknown>) => {
      if (settled) return
      settled = true
      reply(payload)
    }

    const timeoutId = window.setTimeout(() => {
      timeoutIdsRef.current.delete(timeoutId)
      settle({
        type: MARKETPLACE_INSTALL_STATUS_MESSAGE_TYPE,
        pluginUniqueIdentifier: uniqueIdentifier,
        status: 'timeout',
      })
    }, SILENT_INSTALL_TIMEOUT_MS)
    timeoutIdsRef.current.add(timeoutId)

    void install(plugin).then((result) => {
      window.clearTimeout(timeoutId)
      timeoutIdsRef.current.delete(timeoutId)
      settle({
        type: MARKETPLACE_INSTALL_STATUS_MESSAGE_TYPE,
        pluginUniqueIdentifier: uniqueIdentifier,
        ...result,
      })
    })
  }

  const pluginLabel = plugin.label[locale] ?? plugin.label['en-US'] ?? plugin.name
  const detailLabel = t(($) => $['detailPanel.operation.detail'], { ns: 'plugin' })

  return (
    <MarketplaceDetailFrame
      src={marketplaceLinks.plugin(plugin, {
        canInstall: String(canInstallPlugin),
        installed: String(isInstalledAtOpen),
        language: locale,
        source: globalThis.location?.origin,
        theme,
        view: 'modal',
      })}
      title={`${pluginLabel} · ${detailLabel}`}
      onMessage={handleMessage}
    />
  )
}

function LookedUpPluginDetail({ plugin }: { plugin: Plugin }) {
  const { installedInfo } = useCheckInstalled({ pluginIds: [plugin.plugin_id], enabled: true })
  return <PluginDetail isInstalled={Boolean(installedInfo?.[plugin.plugin_id])} plugin={plugin} />
}

export function PluginDetailDialogContent({
  isInstalled,
  plugin,
}: {
  /** Looked up when the dialog opens if the caller does not know it. */
  isInstalled?: boolean
  plugin: Plugin
}) {
  return (
    <MarketplaceDetailDialogSurface>
      {isInstalled === undefined ? (
        <LookedUpPluginDetail plugin={plugin} />
      ) : (
        <PluginDetail isInstalled={isInstalled} plugin={plugin} />
      )}
    </MarketplaceDetailDialogSurface>
  )
}
