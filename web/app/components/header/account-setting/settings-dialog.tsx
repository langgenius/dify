'use client'

import type { AccountSettingTab } from './constants'
import type { SettingsDestination } from './query-params'
import type { IntegrationSection } from '@/app/components/integrations/routes'
import dynamic from 'next/dynamic'
import { useQueryState } from 'nuqs'
import { startTransition, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FullscreenDialog, FullscreenDialogContent } from './fullscreen-dialog'
import {
  isAccountSettingDestination,
  isIntegrationSettingDestination,
  settingsQueryParamName,
  settingsQueryParser,
} from './query-params'

// This controller is mounted globally, so concrete settings surfaces must stay lazy and only
// load after the URL selects their destination.
const AccountSetting = dynamic(
  () => import('@/app/components/header/account-setting').then((module) => module.AccountSetting),
  { ssr: false },
)
const IntegrationsSetting = dynamic(
  () =>
    import('@/app/components/integrations/setting').then((module) => module.IntegrationsSetting),
  { ssr: false },
)

export function SettingsDialog() {
  const { t } = useTranslation(['navigation'])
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

  const handleOpenChange = (open: boolean) => {
    if (!open) void setDestination(null, { history: 'replace', shallow: true })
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
      <FullscreenDialog open={isAccountOpen} onOpenChange={handleOpenChange}>
        <FullscreenDialogContent title={t(($) => $['settings.settings'], { ns: 'navigation' })}>
          {retainedAccountTab && (
            <AccountSetting activeTab={retainedAccountTab} onTabChange={handleDestinationChange} />
          )}
        </FullscreenDialogContent>
      </FullscreenDialog>
      <FullscreenDialog open={isIntegrationOpen} onOpenChange={handleOpenChange}>
        <FullscreenDialogContent title={t(($) => $['settings.integrations'], { ns: 'navigation' })}>
          {retainedIntegrationSection && (
            <IntegrationsSetting
              section={retainedIntegrationSection}
              onSectionChange={handleDestinationChange}
            />
          )}
        </FullscreenDialogContent>
      </FullscreenDialog>
    </>
  )
}
