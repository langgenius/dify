import type { ReactNode } from 'react'
import type { AccountSettingTab } from '../constants'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import { usePrefetchQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { resourceAccessConfigAvailableAtom } from '@/features/system-features/state'
import { getAccessControlTemplateLanguage } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { ACCOUNT_SETTING_TAB } from '../constants'
import { PermissionSetsPanel } from './permission-sets-panel'
import {
  memberListOptions,
  permissionSetListOptions,
  roleCatalogOptions,
  roleListOptions,
} from './queries'
import { RolesPanel } from './roles-panel'

type RolesAndPermissionsTab = Extract<AccountSettingTab, 'permission-set' | 'roles-and-permissions'>

function CloudFeaturesPrefetch() {
  usePrefetchQuery(consoleQuery.features.get.queryOptions())
  return null
}

export function RolesAndPermissionsPage({
  tab,
  onTabChange,
}: {
  tab: RolesAndPermissionsTab
  onTabChange: (tab: RolesAndPermissionsTab) => void
}) {
  const { t } = useTranslation(['navigation', 'permission'])
  const language = getAccessControlTemplateLanguage(useLocale())
  const isResourceAccessConfigAvailable = useAtomValue(resourceAccessConfigAvailableAtom)
  const { data: isCloud } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition === 'CLOUD',
  })
  // Start together what the lists and the editors read one after another.
  usePrefetchQuery(roleListOptions(language))
  usePrefetchQuery(permissionSetListOptions('app', language))
  usePrefetchQuery(permissionSetListOptions('dataset', language))
  usePrefetchQuery(permissionSetListOptions('agent', language))
  usePrefetchQuery(memberListOptions(language))
  usePrefetchQuery(roleCatalogOptions())

  if (!isResourceAccessConfigAvailable) {
    return (
      <>
        {isCloud && <CloudFeaturesPrefetch />}
        <ScrollArea className="min-h-0 flex-1">
          <ScrollBody className="px-4 pt-6 pb-4 sm:px-8">
            <RolesPanel />
          </ScrollBody>
        </ScrollArea>
      </>
    )
  }

  return (
    <Tabs
      value={tab}
      onValueChange={(nextTab: RolesAndPermissionsTab) => onTabChange(nextTab)}
      className="flex min-h-0 flex-1 flex-col pt-6"
    >
      <TabsList className="mx-4 shrink-0 border-b border-divider-subtle sm:mx-8">
        <TabsTab value={ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS}>
          {t(($) => $['role.tab'], { ns: 'permission' })}
        </TabsTab>
        <TabsTab value={ACCOUNT_SETTING_TAB.PERMISSION_SET}>
          {t(($) => $['settings.permissionSet'], { ns: 'navigation' })}
        </TabsTab>
        <TabsIndicator />
      </TabsList>
      <ScrollPanel value={ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS}>
        <RolesPanel />
      </ScrollPanel>
      <ScrollPanel value={ACCOUNT_SETTING_TAB.PERMISSION_SET}>
        <PermissionSetsPanel />
      </ScrollPanel>
    </Tabs>
  )
}

function ScrollBody({ className, children }: { className: string; children: ReactNode }) {
  return (
    <>
      <ScrollAreaViewport
        style={{ overflowX: 'hidden' }}
        className="scroll-pt-5 scroll-pb-4 overscroll-contain"
      >
        <ScrollAreaContent style={{ minWidth: 0 }} className={className}>
          {children}
        </ScrollAreaContent>
      </ScrollAreaViewport>
      <ScrollAreaScrollbar>
        <ScrollAreaThumb />
      </ScrollAreaScrollbar>
    </>
  )
}

/** Scrolls on its own, so the tabs stay in reach and each panel starts at its top. */
function ScrollPanel({ value, children }: { value: RolesAndPermissionsTab; children: ReactNode }) {
  return (
    <TabsPanel
      value={value}
      // The viewport takes focus while it can scroll.
      tabIndex={-1}
      render={<ScrollArea />}
      className="min-h-0 flex-1"
    >
      <ScrollBody className="px-4 pt-5 pb-4 sm:px-8">{children}</ScrollBody>
    </TabsPanel>
  )
}
