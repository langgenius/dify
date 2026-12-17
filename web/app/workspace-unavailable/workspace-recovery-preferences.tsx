'use client'

import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import MenuDialog from '@/app/components/header/account-setting/menu-dialog'
import PreferencePage from '@/app/components/header/account-setting/preference-page'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'

export function WorkspaceRecoveryPreferences() {
  const { t } = useTranslation(['navigation', 'accountSettings'])
  const [destination, setDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)

  return (
    <MenuDialog
      open={destination === 'preferences'}
      title={t(($) => $['settings.preferences'], { ns: 'navigation' })}
      onClose={() => void setDestination(null)}
    >
      <div className="mx-auto h-full w-full max-w-160 overflow-y-auto px-6 pt-18 pb-6 sm:px-10">
        <h2 className="mb-6 title-2xl-semi-bold text-text-primary">
          {t(($) => $['account.general'], { ns: 'accountSettings' })}
        </h2>
        <PreferencePage persistTheme />
      </div>
    </MenuDialog>
  )
}
