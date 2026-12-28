import { ContactsImPlatformRuntimeProvider } from './composition'
import { ContactsImPlatformManagementSurface } from './management-surface'

export function ContactsImPlatformAccountSettingPage({
  canManage,
  organizationId,
}: {
  canManage: boolean
  organizationId: string
}) {
  const organization = {
    canManage,
    organizationId,
    workspaceId: organizationId,
  }

  return (
    <ContactsImPlatformRuntimeProvider organization={organization}>
      <div className="-mt-2">
        <ContactsImPlatformManagementSurface />
      </div>
    </ContactsImPlatformRuntimeProvider>
  )
}
