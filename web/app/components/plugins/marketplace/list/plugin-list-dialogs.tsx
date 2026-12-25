import type { DialogActions } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import type { Plugin } from '@/app/components/plugins/types'
import { Dialog } from '@langgenius/dify-ui/dialog'
import { useRef, useState } from 'react'
import createFoldAnimInto from '@/app/components/plugins/install-plugin/hooks/create-fold-anim-into'
import { InstallFromMarketplaceDialogContent } from '@/app/components/plugins/install-plugin/install-from-marketplace'
import { PluginDetailDialogContent } from '../detail-dialog'
import { MarketplaceInstallPermissionContext } from '../install-permission'

/** What a card's `DialogTrigger` hands to the dialog of its list. */
export type PluginListDialogPayload =
  | {
      type: 'detail'
      /** Left out while the list does not know it yet. */
      isInstalled?: boolean
      plugin: Plugin
    }
  | { type: 'install'; plugin: Plugin }

type Session = {
  id: number
  fold: ReturnType<typeof createFoldAnimInto>
}

type PluginListDialogsProps = {
  /** Whether the plugin detail offers to install. */
  canInstall: boolean
  children: ReactNode
}

/**
 * The dialog that the cards of a `List` open. Place it around everything that can take the place of
 * the list, such as its loading and error states: installing a plugin requests the list again while
 * the dialog still reports the installation.
 */
export function PluginListDialogs({ canInstall, children }: PluginListDialogsProps) {
  const actionsRef = useRef<DialogActions>(null)
  // One per opening, so that a request that outlives its dialog cannot close the next one.
  const [session, setSession] = useState<Session>()

  return (
    <Dialog<PluginListDialogPayload>
      actionsRef={actionsRef}
      onOpenChange={(open, details) => {
        if (open) {
          setSession((previous) => ({
            id: (previous?.id ?? 0) + 1,
            fold: createFoldAnimInto(() => actionsRef.current?.close()),
          }))
        } else if (details.reason !== 'imperative-action' && session?.fold.popupRef.current) {
          // Only the installer attaches its popup: while it installs, it folds into the task list.
          details.cancel()
          session.fold.requestClose()
        } else {
          session?.fold.dispose()
        }
      }}
    >
      {({ payload }) => (
        <>
          {children}
          {payload?.type === 'detail' && (
            <MarketplaceInstallPermissionContext value={canInstall}>
              <PluginDetailDialogContent
                isInstalled={payload.isInstalled}
                plugin={payload.plugin}
              />
            </MarketplaceInstallPermissionContext>
          )}
          {payload?.type === 'install' && session && (
            <InstallFromMarketplaceDialogContent
              key={session.id}
              popupRef={session.fold.popupRef}
              manifest={payload.plugin}
              uniqueIdentifier={payload.plugin.latest_package_identifier}
              onClose={session.fold.close}
              onSuccess={session.fold.close}
              foldIntoTaskTrigger={session.fold.foldIntoAnim}
              setIsInstalling={session.fold.setIsInstalling}
              handleStartToInstall={session.fold.startInstalling}
            />
          )}
        </>
      )}
    </Dialog>
  )
}
