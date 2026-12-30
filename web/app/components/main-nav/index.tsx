'use client'

import type { ReactNode, Ref } from 'react'
import type { MainNavItem } from './components/nav-link'
import { cn } from '@langgenius/dify-ui/cn'
import { Separator } from '@langgenius/dify-ui/separator'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { Suspense, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { DifyLogo } from '@/app/components/base/logo/dify-logo'
import StepByStepTourMount from '@/app/components/step-by-step-tour/mount'
import { workspacePermissionKeysLoadingAtom } from '@/context/permission-state'
import {
  currentWorkspaceLoadingAtom,
  isCurrentWorkspaceDatasetOperatorAtom,
} from '@/context/workspace-state'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { isContactsManagementEnabled } from '@/features/contacts/management/feature-flag'
import { canViewContactsAtom } from '@/features/contacts/permissions'
import { useMarketplace } from '@/features/marketplace/client'
import { useCanViewSkills } from '@/features/skills/permissions'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { useThemePreference } from '@/features/theme/hooks'
import Link from '@/next/link'
import { usePathname } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import AccountSection from './components/account-section'
import ContactSupport from './components/contact-support'
import { EnvironmentBadge } from './components/environment-badge'
import HelpMenu from './components/help-menu'
import MainNavLink, { MainNavLinkSkeleton } from './components/nav-link'
import { MainNavSearchButton } from './components/search-button'
import WebAppsSection from './components/web-apps-section'
import { WorkspaceCard } from './components/workspace-card'
import { isMainNavRouteVisible, MAIN_NAV_ROUTES } from './routes'

export function MainNavLogo() {
  const { data: branding } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (data) => data.branding,
  })
  const appTitle =
    branding.enabled && branding.application_title ? branding.application_title : 'Dify'

  return (
    <Link
      href="/"
      className="flex h-8 shrink-0 items-center overflow-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      aria-label={appTitle}
    >
      {branding.enabled && branding.workspace_logo ? (
        <img src={branding.workspace_logo} className="block h-5.5 w-auto object-contain" alt="" />
      ) : (
        <DifyLogo alt="" />
      )}
    </Link>
  )
}

export function MainNavPanel({ headerAction }: { headerAction: ReactNode }) {
  const { t } = useTranslation(['common', 'navigation', 'contacts'])
  const pathname = usePathname()
  const isCurrentWorkspaceDatasetOperator = useAtomValue(isCurrentWorkspaceDatasetOperatorAtom)
  const canViewContacts = useAtomValue(canViewContactsAtom)
  const marketplaceEnabled = useMarketplace() !== null
  const agentV2Enabled = isAgentV2Enabled()
  const contactsEnabled = isContactsManagementEnabled()
  const canViewSkills = useCanViewSkills()
  const isLoadingWorkspace = useAtomValue(currentWorkspaceLoadingAtom)
  const isLoadingPermissions = useAtomValue(workspacePermissionKeysLoadingAtom)
  const { data: enableSkill, isPending: isLoadingFeatures } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_skill,
    }),
  )

  // Links from the first undecided one on would move when it appears, so they wait for it.
  const isLoadingAccess = isLoadingWorkspace || isLoadingPermissions
  const undecidedKey =
    contactsEnabled && isLoadingAccess
      ? 'contacts'
      : isLoadingAccess || isLoadingFeatures
        ? 'skills'
        : undefined
  const undecidedIndex = MAIN_NAV_ROUTES.findIndex((route) => route.key === undecidedKey)
  const decidedCount = undecidedIndex === -1 ? MAIN_NAV_ROUTES.length : undecidedIndex

  const navItems = useMemo<MainNavItem[]>(
    () =>
      MAIN_NAV_ROUTES.slice(0, decidedCount)
        .filter((route) =>
          isMainNavRouteVisible(route, {
            agentV2Enabled,
            canViewContacts,
            contactsEnabled,
            canViewSkills,
            isCurrentWorkspaceDatasetOperator,
            marketplaceEnabled,
            skillEnabled: enableSkill === true,
          }),
        )
        .map((route) => {
          const label =
            'label' in route
              ? route.label
              : 'ns' in route
                ? t(($) => $[route.labelKey], { ns: route.ns })
                : t(($) => $[route.labelKey], { ns: 'navigation' })

          return {
            href: route.href,
            label,
            active: route.active,
            icon: route.icon,
            activeIcon: route.activeIcon,
          }
        }),
    [
      agentV2Enabled,
      canViewContacts,
      contactsEnabled,
      canViewSkills,
      decidedCount,
      enableSkill,
      isCurrentWorkspaceDatasetOperator,
      marketplaceEnabled,
      t,
    ],
  )

  return (
    <div className="flex min-h-0 w-60 flex-1 flex-col overflow-hidden">
      <div className="flex items-center justify-between ps-4 pe-2 pt-3 pb-2">
        <MainNavLogo />
        {headerAction}
      </div>
      <div className="p-2">
        <WorkspaceCard />
      </div>
      <nav
        aria-label={t(($) => $['navigation.primary'], { ns: 'common' })}
        aria-busy={undecidedKey !== undefined}
        className="isolate flex flex-col gap-px p-2"
      >
        {navItems.map((item) => (
          <MainNavLink key={item.href} item={item} pathname={pathname} />
        ))}
        {MAIN_NAV_ROUTES.slice(decidedCount).map((route) => (
          <MainNavLinkSkeleton key={route.key} />
        ))}
        {!undecidedKey && !isCurrentWorkspaceDatasetOperator && (
          <Suspense fallback={null}>
            <WebAppsSection />
          </Suspense>
        )}
      </nav>
      <EnvironmentBadge />
    </div>
  )
}

export function MainNavFooter({
  helpMenuTriggerRef,
}: {
  helpMenuTriggerRef?: Ref<HTMLButtonElement>
}) {
  const { t } = useTranslation(['navigation'])
  const { data: webappAccountLoginEnabled } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.webapp_account_login_enabled,
    }),
  )
  const { data: visitedAppsHref } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ webapp_url }) => `${webapp_url}/my-apps`,
  })
  const { preference } = useThemePreference()
  const visitedAppsLabel = t(($) => $['mainNav.visitedApps'], { ns: 'navigation' })

  return (
    <div className="w-60 shrink-0">
      {webappAccountLoginEnabled === true && (
        <nav aria-label={visitedAppsLabel} className="px-2">
          <div className="px-1 py-1.5">
            <Separator />
          </div>
          <MainNavLink
            item={{
              href: `${visitedAppsHref}?console_theme=${preference}`,
              label: visitedAppsLabel,
              active: () => false,
              icon: 'i-ri-apps-2-line',
              activeIcon: 'i-ri-apps-2-line',
            }}
            pathname=""
            target="_blank"
            rel="noopener noreferrer"
          >
            <span aria-hidden className="ms-auto i-ri-arrow-right-up-line size-4.5 shrink-0" />
          </MainNavLink>
        </nav>
      )}
      <ContactSupport placement="sidebar" />
      <div className="flex items-center justify-between bg-linear-to-b from-background-body-transparent to-background-body to-50% py-3 ps-3 pe-1 backdrop-blur-[2px]">
        <div className="flex min-w-0 items-center gap-1 overflow-hidden">
          <AccountSection />
        </div>
        <div className="flex shrink-0 items-center justify-center rounded-full p-1">
          <HelpMenu triggerRef={helpMenuTriggerRef} />
        </div>
      </div>
    </div>
  )
}

export function MainNav({ className }: { className?: string }) {
  const { data: brandingEnabled } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (data) => data.branding.enabled,
  })
  const helpMenuTriggerRef = useRef<HTMLButtonElement>(null)

  return (
    <aside
      className={cn(
        'relative flex h-full w-60 shrink-0 flex-col overflow-hidden bg-background-body transition-all',
        className,
      )}
    >
      <MainNavPanel headerAction={<MainNavSearchButton />} />
      <div className="isolate w-60 shrink-0">
        <StepByStepTourMount
          recoveryAnchorRef={brandingEnabled ? undefined : helpMenuTriggerRef}
          className="relative z-1 ms-2.5 mb-1 h-8 w-45.75 overflow-visible"
        />
        <MainNavFooter helpMenuTriggerRef={helpMenuTriggerRef} />
      </div>
    </aside>
  )
}
