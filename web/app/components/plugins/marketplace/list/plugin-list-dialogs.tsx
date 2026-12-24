import type { ReactNode } from 'react'
import type { PluginDetailPayload } from './plugin-list-dialogs-context'
import type { Plugin } from '@/app/components/plugins/types'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useCallback, useState } from 'react'
import InstallFromMarketplace from '@/app/components/plugins/install-plugin/install-from-marketplace'
import { PluginDetailDialogContent } from '../detail-dialog'
import { InstallPluginContext } from './plugin-list-dialogs-context'

/**
 * The dialogs that the cards of a plugin list open. They belong to the list, because a list that
 * leaves out installed plugins removes the card while its dialog still reports the installation.
 */
export function PluginListDialogs({ children }: { children: ReactNode }) {
  const [installation, setInstallation] = useState<{ open: boolean; plugin: Plugin } | null>(null)
  const installPlugin = useCallback((plugin: Plugin) => setInstallation({ open: true, plugin }), [])
  const closeInstallation = useCallback(
    () => setInstallation((current) => current && { ...current, open: false }),
    [],
  )

  return (
    <InstallPluginContext value={installPlugin}>
      <Dialog<PluginDetailPayload>>
        {({ payload }) => (
          <>
            {children}
            {payload && <PluginDetailDialogContent {...payload} />}
          </>
        )}
      </Dialog>
      {installation && (
        <InstallFromMarketplace
          key={installation.plugin.plugin_id}
          open={installation.open}
          manifest={installation.plugin}
          uniqueIdentifier={installation.plugin.latest_package_identifier}
          onClose={closeInstallation}
          onSuccess={closeInstallation}
        />
      )}
    </InstallPluginContext>
  )
}
