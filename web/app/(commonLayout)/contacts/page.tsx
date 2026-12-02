import { ContactsManagementRuntimeProvider } from '@/features/contacts/management/composition'
import { ContactsDirectoryPage } from '@/features/contacts/management/directory-page'
import { isContactsManagementEnabled } from '@/features/contacts/management/feature-flag'
import { notFound } from '@/next/navigation'

export const unstable_dynamicStaleTime = 300

export default function ContactsPage() {
  if (!isContactsManagementEnabled()) notFound()
  return (
    <ContactsManagementRuntimeProvider>
      <ContactsDirectoryPage />
    </ContactsManagementRuntimeProvider>
  )
}
