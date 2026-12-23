'use client'

import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import SignIn from '../sign-in'
import ConfigureConnectionsButton from './configure-connections-button'
import { useOptionalWebAppConnections } from './use-connections'
import { WebAppConnectionDialogContent } from './webapp-connection-dialog-content'

export default function WebAppConnectionControls({
  isResponding = false,
  showSignIn = true,
}: {
  isResponding?: boolean
  showSignIn?: boolean
}) {
  const state = useOptionalWebAppConnections()
  if (!state) return null
  return (
    <div className="flex items-center gap-2">
      {showSignIn && <SignIn />}
      {state.status !== 'inactive' && state.status !== 'sign-in-required' && (
        <Dialog>
          <DialogTrigger render={<ConfigureConnectionsButton services={state.services} />} />
          <WebAppConnectionDialogContent isResponding={isResponding} />
        </Dialog>
      )}
    </div>
  )
}
