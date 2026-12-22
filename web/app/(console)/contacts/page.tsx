import { ContactsManagementRuntimeProvider } from '@/features/contacts/management/composition'
import { ContactsDirectoryPage } from '@/features/contacts/management/directory-page'
import { isContactsManagementEnabled } from '@/features/contacts/management/feature-flag'
import ConsoleNotFound from '../not-found'

export default function ContactsPage() {
  if (!isContactsManagementEnabled()) return <ConsoleNotFound />

  return (
    <ContactsManagementRuntimeProvider>
      <ContactsDirectoryPage />
    </ContactsManagementRuntimeProvider>
  )
}
