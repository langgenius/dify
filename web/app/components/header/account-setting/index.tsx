'use client'

import type { AccountSettingTab } from '@/app/components/header/account-setting/constants'
import { cn } from '@langgenius/dify-ui/cn'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { lazy, Suspense, useDeferredValue, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import BillingPage from '@/app/components/billing/billing-page'
import CustomPage from '@/app/components/custom/custom-page'
import { ACCOUNT_SETTING_TAB } from '@/app/components/header/account-setting/constants'
import MenuDialog from '@/app/components/header/account-setting/menu-dialog'
import { useDocLink } from '@/context/i18n'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import {
  currentWorkspaceAtom,
  isCurrentWorkspaceDatasetOperatorAtom,
  isCurrentWorkspaceManagerAtom,
  isCurrentWorkspaceOwnerAtom,
} from '@/context/workspace-state'
import { env } from '@/env'
import { selectIMCentrallyManaged } from '@/features/contacts/im-capability'
import { isContactsImPlatformEnabled } from '@/features/contacts/im-platform/feature-flag'
import { canReadNetworkAccessAtom } from '@/features/network-access/permissions'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import AccessRulesPage from './access-rules-page'
import IpPoliciesPage from './ip-policies-page'
import { MembersPage } from './members-page'
import PermissionsPage from './permissions-page'
import PreferencePage from './preference-page'
import ResourceAccessTokenPage from './resource-access-token-page'
import UsageLimitsPage from './usage-limits-page'
import WorkflowLogArchivesPage from './workflow-log-archives-page'

const ContactsImPlatformAccountSettingPage = lazy(() =>
  import('@/features/contacts/im-platform/account-setting-page').then((module) => ({
    default: module.ContactsImPlatformAccountSettingPage,
  })),
)

const iconClassName = `
  size-4 shrink-0 sm:me-2
`

type IAccountSettingProps = {
  open?: boolean
  onCancelAction: () => void
  activeTab: AccountSettingTab
  onTabChangeAction: (tab: AccountSettingTab) => void
}

type GroupItem = {
  key: AccountSettingTab
  name: string
  title?: string
  description?: string
  docLink?: { href: string; label: string }
  icon: React.JSX.Element
  activeIcon: React.JSX.Element
}

export default function AccountSetting({
  open = true,
  onCancelAction,
  activeTab,
  onTabChangeAction,
}: IAccountSettingProps) {
  const { t } = useTranslation(['navigation'])

  return (
    <MenuDialog
      open={open}
      title={t(($) => $['settings.settings'], { ns: 'navigation' })}
      onClose={onCancelAction}
    >
      <AccountSettingContent activeTab={activeTab} onTabChangeAction={onTabChangeAction} />
    </MenuDialog>
  )
}

function AccountSettingContent({
  activeTab,
  onTabChangeAction,
}: Pick<IAccountSettingProps, 'activeTab' | 'onTabChangeAction'>) {
  const { t } = useTranslation([
    'appLog',
    'billing',
    'common',
    'custom',
    'navigation',
    'accountSettings',
    'contacts',
  ])
  const featuresQuery = useQuery(consoleQuery.features.get.queryOptions())
  const enableReplaceWebAppLogo = featuresQuery.data?.can_replace_logo
  const docLink = useDocLink()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const currentWorkspace = useAtomValue(currentWorkspaceAtom)
  const isCurrentWorkspaceOwner = useAtomValue(isCurrentWorkspaceOwnerAtom)
  const isCurrentWorkspaceDatasetOperator = useAtomValue(isCurrentWorkspaceDatasetOperatorAtom)
  const isRbacEnabled = systemFeatures.rbac_enabled
  const canViewAccessTokens = env.NEXT_PUBLIC_ENABLE_ACCESS_TOKEN && isCurrentWorkspaceOwner
  const canManageWorkspaceRoles =
    isRbacEnabled && hasPermission(workspacePermissionKeys, 'workspace.role.manage')
  const canViewBilling =
    systemFeatures.deployment_edition === 'CLOUD' && !isCurrentWorkspaceDatasetOperator
  const canViewWorkflowLogArchives =
    systemFeatures.deployment_edition === 'CLOUD' && isCurrentWorkspaceManager
  const canViewContactsImPlatform =
    isCurrentWorkspaceManager &&
    featuresQuery.isSuccess &&
    isContactsImPlatformEnabled(selectIMCentrallyManaged(featuresQuery.data))
  const canViewIpPolicies = useAtomValue(canReadNetworkAccessAtom)
  const activeMenu = (() => {
    if (activeTab === ACCOUNT_SETTING_TAB.IP_POLICIES && !canViewIpPolicies)
      return ACCOUNT_SETTING_TAB.MEMBERS
    if (activeTab === ACCOUNT_SETTING_TAB.BILLING && !canViewBilling)
      return ACCOUNT_SETTING_TAB.PREFERENCES
    if (activeTab === ACCOUNT_SETTING_TAB.WORKFLOW_LOG_ARCHIVES && !canViewWorkflowLogArchives)
      return ACCOUNT_SETTING_TAB.MEMBERS
    if (activeTab === ACCOUNT_SETTING_TAB.IM_PLATFORM && !canViewContactsImPlatform)
      return ACCOUNT_SETTING_TAB.MEMBERS
    if (
      (activeTab === ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS ||
        activeTab === ACCOUNT_SETTING_TAB.PERMISSION_SET) &&
      !canManageWorkspaceRoles
    )
      return ACCOUNT_SETTING_TAB.MEMBERS
    if (activeTab === ACCOUNT_SETTING_TAB.ACCESS_TOKEN && !canViewAccessTokens)
      return ACCOUNT_SETTING_TAB.MEMBERS
    return activeTab
  })()
  // Deferring the suspended tab selection prevents synchronous store updates (such as URL state)
  // from tearing down the current settings panel into a Suspense fallback on tab changes.
  const deferredMenu = useDeferredValue(activeMenu)
  const isMenuTransitioning = deferredMenu !== activeMenu
  const scrollContainerRef = useRef<HTMLDivElement>(null)

  const settingItems: GroupItem[] = [
    {
      key: ACCOUNT_SETTING_TAB.MEMBERS,
      name: t(($) => $['settings.members'], { ns: 'navigation' }),
      icon: <span className={cn('i-ri-group-2-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-group-2-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.IM_PLATFORM,
      name: t(($) => $['imPlatform.title'], { ns: 'contacts' }),
      description: t(($) => $['imPlatform.description'], { ns: 'contacts' }),
      docLink: {
        href: docLink('/use-dify/workspace/channels/overview'),
        label: t(($) => $['imPlatform.learnMore'], { ns: 'contacts' }),
      },
      icon: <span className={cn('i-ri-chat-ai-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-chat-ai-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.IP_POLICIES,
      name: t(($) => $['settings.ipPolicies'], { ns: 'common' }),
      icon: <span className={cn('i-ri-shield-keyhole-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-shield-keyhole-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS,
      name: t(($) => $['settings.rolesAndPermissions'], { ns: 'navigation' }),
      icon: <span className={cn('i-ri-shield-user-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-shield-user-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.PERMISSION_SET,
      name: t(($) => $['settings.permissionSet'], { ns: 'navigation' }),
      description: t(($) => $['settings.permissionSetDescription'], { ns: 'navigation' }),
      icon: <span className={cn('i-ri-lock-2-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-lock-2-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.ACCESS_TOKEN,
      name: t(($) => $['settings.accessToken'], { ns: 'navigation' }),
      description: t(($) => $['settings.accessTokenDescription'], { ns: 'navigation' }),
      icon: <span className={cn('i-ri-key-2-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-key-2-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.BILLING,
      name: t(($) => $['settings.billing'], { ns: 'navigation' }),
      description: t(($) => $['plansCommon.receiptInfo'], { ns: 'billing' }),
      icon: <span className={cn('i-ri-money-dollar-circle-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-money-dollar-circle-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.WORKFLOW_LOG_ARCHIVES,
      name: t(($) => $['archives.title'], { ns: 'appLog' }),
      description: t(($) => $['archives.description'], { ns: 'appLog' }),
      icon: <span className={cn('i-ri-archive-drawer-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-archive-drawer-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.USAGE_LIMITS,
      name: t(($) => $['settings.usageLimits'], { ns: 'navigation' }),
      icon: <span className={cn('i-ri-speed-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-speed-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.CUSTOM,
      name: t(($) => $.custom, { ns: 'custom' }),
      icon: <span className={cn('i-ri-color-filter-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-color-filter-fill', iconClassName)} />,
    },
    {
      key: ACCOUNT_SETTING_TAB.PREFERENCES,
      name: t(($) => $['settings.preferences'], { ns: 'navigation' }),
      title: t(($) => $['account.general'], { ns: 'accountSettings' }),
      icon: <span className={cn('i-ri-equalizer-2-line', iconClassName)} />,
      activeIcon: <span className={cn('i-ri-equalizer-2-fill', iconClassName)} />,
    },
  ]
  const activeItem = settingItems.find((item) => item.key === activeMenu)

  const visibleSettingItems: GroupItem[] = (() => {
    const visibleTabs: AccountSettingTab[] = []

    visibleTabs.push(ACCOUNT_SETTING_TAB.MEMBERS)
    if (canViewIpPolicies) visibleTabs.push(ACCOUNT_SETTING_TAB.IP_POLICIES)

    if (canViewContactsImPlatform) visibleTabs.push(ACCOUNT_SETTING_TAB.IM_PLATFORM)

    if (canManageWorkspaceRoles) {
      visibleTabs.push(ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS)
      visibleTabs.push(ACCOUNT_SETTING_TAB.PERMISSION_SET)
    }

    if (canViewAccessTokens) visibleTabs.push(ACCOUNT_SETTING_TAB.ACCESS_TOKEN)

    if (canViewBilling) visibleTabs.push(ACCOUNT_SETTING_TAB.BILLING)

    if (enableReplaceWebAppLogo || systemFeatures.deployment_edition === 'CLOUD')
      visibleTabs.push(ACCOUNT_SETTING_TAB.CUSTOM)

    if (canViewWorkflowLogArchives) visibleTabs.push(ACCOUNT_SETTING_TAB.WORKFLOW_LOG_ARCHIVES)
    if (!isCurrentWorkspaceDatasetOperator) visibleTabs.push(ACCOUNT_SETTING_TAB.USAGE_LIMITS)

    return visibleTabs
      .map((tab) => settingItems.find((item) => item.key === tab))
      .filter((item): item is GroupItem => Boolean(item))
  })()

  const preferenceItem = settingItems.find((item) => item.key === ACCOUNT_SETTING_TAB.PREFERENCES)

  const menuItems = [
    {
      key: 'workspace-group',
      name: t(($) => $['settings.workspace'], { ns: 'navigation' }),
      items: visibleSettingItems,
    },
    {
      key: 'user-group',
      items: preferenceItem ? [preferenceItem] : [],
    },
  ]

  return (
    <div className="mx-auto flex h-screen w-full max-w-270 px-4">
      <div className="flex w-11 shrink-0 flex-col pe-2 sm:w-56 sm:ps-4 sm:pe-6">
        <div className="invisible mt-6 mb-8 flex h-9.5 items-center px-3 title-2xl-semi-bold whitespace-nowrap text-text-primary sm:visible">
          {t(($) => $['settings.settings'], { ns: 'navigation' })}
        </div>
        <div className="w-full">
          {menuItems.map((menuItem) => (
            <div
              key={menuItem.key}
              className={cn(menuItem.key === 'workspace-group' ? 'mb-2' : 'mt-2')}
            >
              {menuItem.name && (
                <div className="hidden h-7 items-center px-3 system-xs-medium-uppercase text-text-tertiary sm:flex">
                  {menuItem.name}
                </div>
              )}
              <div
                className={cn(
                  menuItem.key === 'user-group' && 'border-t border-divider-subtle pt-3',
                )}
              >
                {menuItem.items.map((item) => (
                  <button
                    type="button"
                    key={item.key}
                    className={cn(
                      'mb-0.5 flex h-8 w-full items-center justify-center rounded-lg px-2 text-start text-sm focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden sm:justify-start sm:px-3',
                      activeMenu === item.key
                        ? 'bg-state-base-active system-sm-semibold text-components-menu-item-text-active'
                        : 'system-sm-medium text-components-menu-item-text',
                    )}
                    aria-label={item.name}
                    aria-current={activeMenu === item.key ? 'page' : undefined}
                    title={item.name}
                    onClick={() => {
                      onTabChangeAction(item.key)
                    }}
                  >
                    {activeMenu === item.key ? item.activeIcon : item.icon}
                    <div className="hidden truncate sm:block">{item.name}</div>
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="relative flex min-h-0 min-w-0 flex-1">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-y-0 inset-s-full w-screen bg-components-panel-bg"
        />
        <ScrollArea className="flex h-full min-h-0 min-w-0 flex-1 flex-col bg-components-panel-bg">
          {activeMenu !== ACCOUNT_SETTING_TAB.IP_POLICIES && (
            <div className="mx-4 flex min-h-15 shrink-0 items-end bg-components-panel-bg pe-12 pt-8 pb-2 sm:mx-8">
              <div className="min-w-0 flex-1">
                <h3 className="title-2xl-semi-bold text-text-primary">
                  {activeItem?.title ?? activeItem?.name}
                </h3>
                {activeItem?.description && (
                  <p className="mt-1 system-sm-regular wrap-break-word whitespace-normal text-text-tertiary">
                    {activeItem.description}
                    {activeItem?.docLink && (
                      <a
                        href={activeItem.docLink.href}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="ms-0.5 inline-flex items-center text-text-accent focus-visible:rounded-sm focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
                      >
                        {activeItem.docLink.label}
                        <span aria-hidden className="i-ri-external-link-line size-3" />
                      </a>
                    )}
                  </p>
                )}
              </div>
            </div>
          )}
          <ScrollAreaViewport
            ref={scrollContainerRef}
            style={{ overflowX: 'hidden' }}
            className="min-h-0 flex-1 overscroll-contain"
          >
            <ScrollAreaContent
              style={{ minWidth: 0 }}
              className="min-h-full w-full max-w-full pb-4"
            >
              <div
                aria-busy={isMenuTransitioning || undefined}
                className={cn(
                  'max-w-full min-w-0 px-4 pt-6 sm:px-8',
                  isMenuTransitioning && 'opacity-60 transition-opacity',
                )}
              >
                {/* First-use translations and queries must not suspend the dialog shell. */}
                <Suspense fallback={<LoadingPlaceholder className="py-10" />}>
                  {deferredMenu === ACCOUNT_SETTING_TAB.MEMBERS && <MembersPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.IM_PLATFORM && (
                    <ContactsImPlatformAccountSettingPage
                      canManage={isCurrentWorkspaceManager}
                      organizationId={currentWorkspace.id}
                    />
                  )}
                  {deferredMenu === ACCOUNT_SETTING_TAB.IP_POLICIES && <IpPoliciesPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.ROLES_AND_PERMISSIONS && (
                    <PermissionsPage containerRef={scrollContainerRef} />
                  )}
                  {deferredMenu === ACCOUNT_SETTING_TAB.PERMISSION_SET && <AccessRulesPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.ACCESS_TOKEN && <ResourceAccessTokenPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.BILLING && <BillingPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.WORKFLOW_LOG_ARCHIVES && (
                    <WorkflowLogArchivesPage />
                  )}
                  {deferredMenu === ACCOUNT_SETTING_TAB.USAGE_LIMITS && <UsageLimitsPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.CUSTOM && <CustomPage />}
                  {deferredMenu === ACCOUNT_SETTING_TAB.PREFERENCES && <PreferencePage />}
                </Suspense>
              </div>
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar>
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>
      </div>
    </div>
  )
}
