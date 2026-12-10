'use client'

import type { AccountSettingTab } from './constants'
import type { SettingsDestination } from './query-params'
import type { IntegrationSection } from '@/app/components/integrations/routes'
import dynamic from 'next/dynamic'
import { useQueryState } from 'nuqs'
import { startTransition, useState } from 'react'
import {
  isAccountSettingDestination,
  isIntegrationSettingDestination,
  settingsQueryParamName,
  settingsQueryParser,
} from './query-params'

// This controller is mounted globally, so concrete settings surfaces must stay lazy and only
// load after the URL selects their destination.
const AccountSetting = dynamic(() => import('@/app/components/header/account-setting'), {
  ssr: false,
})
const IntegrationsSettingModal = dynamic(() => import('@/app/components/integrations/modal'), {
  ssr: false,
})

export function SettingsModal() {
  const [destination, setDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const isAccountOpen = isAccountSettingDestination(destination)
  const isIntegrationOpen = isIntegrationSettingDestination(destination)
  const [retainedAccountTab, setRetainedAccountTab] = useState<AccountSettingTab | null>(() =>
    isAccountOpen ? destination : null,
  )
  const [retainedIntegrationSection, setRetainedIntegrationSection] =
    useState<IntegrationSection | null>(() => (isIntegrationOpen ? destination : null))

  if (isAccountOpen && destination !== retainedAccountTab) setRetainedAccountTab(destination)
  if (isIntegrationOpen && destination !== retainedIntegrationSection)
    setRetainedIntegrationSection(destination)

  const handleClose = () => {
    void setDestination(null, { history: 'replace', shallow: true })
  }

  const handleDestinationChange = (nextDestination: SettingsDestination) => {
    startTransition(() => {
      void setDestination(nextDestination, {
        history: 'replace',
        shallow: true,
        startTransition,
      })
    })
  }

  return (
    <>
      {retainedAccountTab && (
        <AccountSetting
          open={isAccountOpen}
          activeTab={retainedAccountTab}
          onCancelAction={handleClose}
          onTabChangeAction={handleDestinationChange}
        />
      )}
      {retainedIntegrationSection && (
        <IntegrationsSettingModal
          open={isIntegrationOpen}
          section={retainedIntegrationSection}
          onCancel={handleClose}
          onSectionChange={handleDestinationChange}
        />
      )}
    </>
  )
}
