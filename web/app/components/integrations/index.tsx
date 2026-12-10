'use client'

import type { CSSProperties, ReactNode } from 'react'
import type { IntegrationSection } from './routes'
import type { DocPathWithoutLang } from '@/types/doc-paths'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerTrigger,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { Suspense, useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { UpdateSettingDialog } from '@/app/components/header/account-setting/update-setting-dialog'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useDocLink } from '@/context/i18n'
import { useMarketplace } from '@/features/marketplace/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { useRouter } from '@/next/navigation'
import { getPluginCategoryBySection, useIntegrationNav } from './hooks/use-integration-nav'
import { useIntegrationPermissions } from './hooks/use-integration-permissions'
import { useIntegrationSection } from './hooks/use-integration-section'
import {
  buildIntegrationPath,
  buildMarketplaceUrlPathByIntegrationSection,
  toolCategoryBySection,
} from './routes'
import IntegrationSectionRenderer from './section-renderer'
import { IntegrationSidebarActions, IntegrationSidebarUtilityActions } from './sidebar-actions'
import { IntegrationSidebarNavItem } from './sidebar-nav-item'
import {
  integrationSidebarInactiveNavItemClassName,
  integrationSidebarNavItemClassName,
} from './sidebar-nav-item-styles'

type IntegrationsPageProps = {
  onSectionChange?: (section: IntegrationSection) => void
  section?: IntegrationSection
  syncDocumentTitle?: boolean
}

const IntegrationsDocumentTitle = ({ title }: { title: string }) => {
  useDocumentTitle(title)

  return null
}

// Sections without a documentation page, such as the malware scanners, show no learn-more link.
const headerDescriptionDocPaths: Partial<Record<IntegrationSection, DocPathWithoutLang>> = {
  provider: '/use-dify/workspace/model-providers',
  'data-source':
    '/develop-plugin/dev-guides-and-walkthroughs/datasource-plugin#data-source-plugin-types',
  builtin: '/use-dify/workspace/tools',
  'custom-tool': '/use-dify/workspace/tools#swagger-api',
  'workflow-tool': '/use-dify/workspace/tools#workflow',
  mcp: '/use-dify/workspace/tools#mcp',
  'custom-endpoint': '/develop-plugin/dev-guides-and-walkthroughs/endpoint',
  trigger: '/develop-plugin/dev-guides-and-walkthroughs/trigger-plugin',
  extension: '/use-dify/workspace/api-extension/api-extension',
  'agent-strategy': '/develop-plugin/dev-guides-and-walkthroughs/agent-strategy-plugin',
}

type DescriptionWithLearnMoreProps = {
  children: ReactNode
  href: string
  label: string
}

const DescriptionWithLearnMore = ({ children, href, label }: DescriptionWithLearnMoreProps) => {
  const title = typeof children === 'string' ? children : undefined

  return (
    <span className="inline-flex max-w-full min-w-0 items-center gap-0.5">
      <span className="min-w-0 wrap-break-word whitespace-normal sm:truncate" title={title}>
        {children}
      </span>
      <TextLink className="shrink-0" href={href} target="_blank">
        {label}
      </TextLink>
    </span>
  )
}

function ToolsDisclosureIcon({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden="true"
      className={className}
      viewBox="0 0 12 14.0003"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
    >
      <path d="M8 10.0003H4V8.66693H8V10.0003Z" fill="currentColor" />
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M11.5814 2.43842L9.84375 5.3336H11.3333C11.7015 5.3336 12 5.63208 12 6.00027V13.3336C11.9998 13.7016 11.7014 14.0003 11.3333 14.0003H0.666667C0.298582 14.0003 0.000170884 13.7016 0 13.3336V6.00027C0 5.63208 0.298477 5.3336 0.666667 5.3336H8.28906L10.4382 1.75222L11.5814 2.43842ZM1.33333 12.6669H10.6667V6.66693H1.33333V12.6669Z"
        fill="currentColor"
      />
      <path
        d="M2.79297 1.4612C2.87822 1.2907 3.12178 1.2907 3.20703 1.4612L3.50521 2.05821C3.52758 2.10284 3.56408 2.13873 3.60872 2.16107L4.20573 2.4599C4.37584 2.54523 4.37584 2.78798 4.20573 2.87331L3.60872 3.17214C3.564 3.19452 3.52757 3.23092 3.50521 3.27566L3.20703 3.87201C3.12178 4.04251 2.87822 4.04251 2.79297 3.87201L2.49479 3.27566C2.47243 3.23092 2.436 3.19452 2.39128 3.17214L1.79427 2.87331C1.62416 2.78798 1.62416 2.54523 1.79427 2.4599L2.39128 2.16107C2.43592 2.13873 2.47242 2.10284 2.49479 2.05821L2.79297 1.4612Z"
        fill="currentColor"
      />
      <path
        d="M6.4082 0.159771C6.51476 -0.0532568 6.81858 -0.0532568 6.92513 0.159771L7.29818 0.905864C7.32618 0.96178 7.37176 1.0068 7.42773 1.03477L8.17318 1.40782C8.38631 1.51438 8.38631 1.81884 8.17318 1.9254L7.42773 2.29844C7.37177 2.32641 7.32618 2.37144 7.29818 2.42735L6.92513 3.17344C6.81858 3.38649 6.51475 3.38649 6.4082 3.17344L6.03516 2.42735C6.00715 2.37144 5.96157 2.32641 5.9056 2.29844L5.16016 1.9254C4.94702 1.81884 4.94702 1.51438 5.16016 1.40782L5.9056 1.03477C5.96157 1.0068 6.00715 0.96178 6.03516 0.905864L6.4082 0.159771Z"
        fill="currentColor"
      />
    </svg>
  )
}

type IntegrationSidebarNav = ReturnType<typeof useIntegrationNav>
type IntegrationSidebarPermission = ReturnType<typeof useIntegrationPermissions>

type IntegrationSidebarProps = {
  placement: 'inline' | 'drawer'
  navigationTitleId: string
  section: IntegrationSection
  reserveInstallActionSlot: boolean
  showInstallAction: boolean
  canInstallPlugin: boolean
  onSwitchToMarketplace: () => void
  isToolsExpanded: boolean
  onToolsOpenChange: (open: boolean) => void
  toolsNavItemClassName: string
  toolsNavItemContent: ReactNode
  providerItem: IntegrationSidebarNav['providerItem']
  toolItems: IntegrationSidebarNav['toolItems']
  dataSourceItem: IntegrationSidebarNav['dataSourceItem']
  secondaryItems: IntegrationSidebarNav['secondaryItems']
  customEndpointItem: IntegrationSidebarNav['customEndpointItem']
  fileScanItem: IntegrationSidebarNav['fileScanItem']
  onSelect?: (section: IntegrationSection) => void
  showUtilityActions: boolean
  canDebugger: boolean
  permission: IntegrationSidebarPermission['permission']
  showPermissionQuickPanel: boolean
  isPermissionUpdatePending: boolean
  onPermissionChange: IntegrationSidebarPermission['handlePermissionChange']
}

const IntegrationSidebar = ({
  placement,
  navigationTitleId,
  section,
  reserveInstallActionSlot,
  showInstallAction,
  canInstallPlugin,
  onSwitchToMarketplace,
  isToolsExpanded,
  onToolsOpenChange,
  toolsNavItemClassName,
  toolsNavItemContent,
  providerItem,
  toolItems,
  dataSourceItem,
  secondaryItems,
  customEndpointItem,
  fileScanItem,
  onSelect,
  showUtilityActions,
  canDebugger,
  permission,
  showPermissionQuickPanel,
  isPermissionUpdatePending,
  onPermissionChange,
}: IntegrationSidebarProps) => {
  const { t } = useTranslation(['navigation'])
  const inDrawer = placement === 'drawer'
  const titleId = `${navigationTitleId}-${placement}`

  return (
    <div
      className={cn(
        'flex shrink-0 flex-col bg-components-panel-bg px-2 py-2 transition-[width]',
        inDrawer
          ? 'h-full w-full items-stretch overflow-y-auto'
          : 'w-50 items-end border-e border-divider-burn max-md:hidden',
      )}
      data-step-by-step-tour-target={inDrawer ? undefined : STEP_BY_STEP_TOUR_TARGETS.integration}
    >
      <div
        className={cn('flex min-h-0 flex-1 flex-col gap-0.5 pb-4', inDrawer ? 'w-full' : 'w-46')}
      >
        <div
          className={cn(
            'flex shrink-0 items-start ps-2.5 pe-0',
            reserveInstallActionSlot ? 'h-14 pt-1 pb-7' : 'mb-3 pt-1 pb-0.5',
          )}
        >
          <div className="flex h-6 min-w-0 flex-1 items-center justify-center">
            <div id={titleId} className="min-w-0 flex-1 title-2xl-semi-bold text-text-primary">
              {t(($) => $['settings.integrations'], { ns: 'navigation' })}
            </div>
          </div>
        </div>
        {showInstallAction && (
          <IntegrationSidebarActions
            canManagement={canInstallPlugin}
            installContextCategory={getPluginCategoryBySection(section)}
            onSwitchToMarketplace={onSwitchToMarketplace}
          />
        )}
        {!showInstallAction && reserveInstallActionSlot && (
          <div aria-hidden="true" className="h-8 w-full shrink-0" />
        )}
        <nav
          aria-labelledby={titleId}
          className={cn('shrink-0 space-y-px', reserveInstallActionSlot ? 'mt-6' : 'py-4')}
        >
          <IntegrationSidebarNavItem item={providerItem} onSelect={onSelect} section={section} />
          <Collapsible open={isToolsExpanded} onOpenChange={onToolsOpenChange}>
            <CollapsibleTrigger
              className={cn(
                toolsNavItemClassName,
                'min-h-8 touch-manipulation justify-between border-none bg-transparent select-none data-panel-open:text-components-menu-item-text',
              )}
            >
              {toolsNavItemContent}
            </CollapsibleTrigger>
            <CollapsiblePanel className="relative space-y-px before:absolute before:inset-s-[17.5px] before:-top-px before:bottom-0 before:w-px before:bg-divider-regular">
              {toolItems.map((item) => (
                <IntegrationSidebarNavItem
                  key={item.label}
                  item={item}
                  onSelect={onSelect}
                  section={section}
                />
              ))}
            </CollapsiblePanel>
          </Collapsible>
          <IntegrationSidebarNavItem item={dataSourceItem} onSelect={onSelect} section={section} />
          {secondaryItems.map((item) => (
            <IntegrationSidebarNavItem
              key={item.label}
              item={item}
              onSelect={onSelect}
              section={section}
            />
          ))}
          <IntegrationSidebarNavItem
            item={customEndpointItem}
            onSelect={onSelect}
            section={section}
          />
          {fileScanItem && (
            <IntegrationSidebarNavItem item={fileScanItem} onSelect={onSelect} section={section} />
          )}
        </nav>
      </div>
      {showUtilityActions && (
        <IntegrationSidebarUtilityActions
          canDebugger={canDebugger}
          permission={permission}
          showPermissionQuickPanel={showPermissionQuickPanel}
          permissionUpdatePending={isPermissionUpdatePending}
          onPermissionChange={onPermissionChange}
        />
      )}
    </div>
  )
}

export default function IntegrationsPage({
  onSectionChange,
  section: routeSection,
  syncDocumentTitle = false,
}: IntegrationsPageProps) {
  const { t } = useTranslation(['navigation', 'modelProvider', 'common'])
  const navigationTitleId = useId()
  const isAtLeastMd = useMediaQuery('(width >= 48rem)', {})
  const docLink = useDocLink()
  const router = useRouter()
  const section = useIntegrationSection(routeSection)
  const {
    canDebugger,
    canInstallPlugin,
    canDeletePlugin,
    canUpdatePlugin,
    handlePermissionChange,
    isPermissionUpdatePending,
    isPluginCategory,
    isReferenceSettingLoading,
    permission,
    showPermissionQuickPanel,
    showPluginCategorySetting,
  } = useIntegrationPermissions(section)
  const [providerSearchText, setProviderSearchText] = useState('')
  const [navigationOpenedOn, setNavigationOpenedOn] = useState<{
    section: IntegrationSection
  } | null>(null)
  if (isAtLeastMd && navigationOpenedOn) setNavigationOpenedOn(null)
  const navigationOpen = navigationOpenedOn?.section === section
  const showInstallAction = canInstallPlugin
  const reserveInstallActionSlot = showInstallAction || isReferenceSettingLoading
  const showUtilityActions = canDebugger || showPermissionQuickPanel
  const {
    activeItem,
    customEndpointItem,
    dataSourceItem,
    fileScanItem,
    integrationHeader,
    providerItem,
    secondaryItems,
    toolItems,
  } = useIntegrationNav(section)
  const integrationsTitle = t(($) => $['mainNav.integrations'], { ns: 'navigation' })
  const sectionTitle = integrationHeader?.title ?? activeItem?.label ?? integrationsTitle
  const isToolSection = Boolean(toolCategoryBySection[section])
  const [isToolsExpanded, setIsToolsExpanded] = useState(isToolSection)
  const [wasToolSection, setWasToolSection] = useState(isToolSection)
  if (wasToolSection !== isToolSection) {
    setWasToolSection(isToolSection)
    if (isToolSection) setIsToolsExpanded(true)
  }
  const useFillLayout =
    section === 'provider' ||
    section === 'data-source' ||
    section === 'custom-endpoint' ||
    section === 'file-scan' ||
    isToolSection ||
    isPluginCategory
  const scrollAreaLabel = sectionTitle
  const sidebarWidthStyle = {
    '--integrations-sidebar-width': '200px',
    '--model-provider-warning-left': 'calc(240px + 200px)',
  } as CSSProperties &
    Record<'--integrations-sidebar-width' | '--model-provider-warning-left', string>
  const pluginSettingCategory = getPluginCategoryBySection(section)
  const pluginSettingAction =
    showPluginCategorySetting && pluginSettingCategory ? (
      <div
        data-step-by-step-tour-target={
          section === 'builtin' ? STEP_BY_STEP_TOUR_TARGETS.integrationUpdateSettings : undefined
        }
      >
        <UpdateSettingDialog category={pluginSettingCategory} />
      </div>
    ) : undefined
  const marketplace = useMarketplace()
  const marketplaceUrlPath = buildMarketplaceUrlPathByIntegrationSection(section)
  const headerDescription =
    integrationHeader?.description ??
    (section === 'provider'
      ? t(($) => $['modelProvider.pageDesc'], { ns: 'modelProvider' })
      : undefined)
  const headerDescriptionDocPath = headerDescriptionDocPaths[section]
  const headerDescriptionWithLink =
    headerDescription && headerDescriptionDocPath ? (
      <DescriptionWithLearnMore
        href={docLink(headerDescriptionDocPath)}
        label={t(($) => $['modelProvider.learnMore'], { ns: 'modelProvider' })}
      >
        {headerDescription}
      </DescriptionWithLearnMore>
    ) : (
      headerDescription
    )
  const handleSwitchToMarketplace = () => {
    if (!marketplace) return

    window.open(
      marketplace.page(marketplaceUrlPath, undefined, window.location.origin),
      '_blank',
      'noopener,noreferrer',
    )
  }
  const handleSelectSection = (nextSection: IntegrationSection) => {
    setNavigationOpenedOn(null)
    if (onSectionChange) {
      onSectionChange(nextSection)
      return
    }

    router.push(buildIntegrationPath(nextSection))
  }
  const handleToolsOpenChange = (open: boolean) => {
    setIsToolsExpanded(open)
    if (open && section !== 'builtin') handleSelectSection('builtin')
  }
  const toolsNavItemClassName = cn(
    integrationSidebarNavItemClassName,
    integrationSidebarInactiveNavItemClassName,
    'group/collapsible',
  )
  const toolsNavItemContent = (
    <>
      <span aria-hidden className="flex size-5 shrink-0 items-center justify-center">
        <ToolsDisclosureIcon className="h-3.5 w-3 group-hover/collapsible:hidden group-focus-visible/collapsible:hidden" />
        <span className="i-ri-arrow-down-s-line hidden size-4 transition-transform duration-100 ease-out group-hover/collapsible:inline-block group-focus-visible/collapsible:inline-block group-data-panel-open/collapsible:rotate-180 motion-reduce:transition-none" />
      </span>
      <span className="min-w-0 flex-1 truncate">
        {t(($) => $['menus.tools'], { ns: 'navigation' })}
      </span>
    </>
  )
  const drawerSidebar = (
    <IntegrationSidebar
      placement="drawer"
      navigationTitleId={navigationTitleId}
      section={section}
      reserveInstallActionSlot={reserveInstallActionSlot}
      showInstallAction={showInstallAction}
      canInstallPlugin={canInstallPlugin}
      onSwitchToMarketplace={handleSwitchToMarketplace}
      isToolsExpanded={isToolsExpanded}
      onToolsOpenChange={handleToolsOpenChange}
      toolsNavItemClassName={toolsNavItemClassName}
      toolsNavItemContent={toolsNavItemContent}
      providerItem={providerItem}
      toolItems={toolItems}
      dataSourceItem={dataSourceItem}
      secondaryItems={secondaryItems}
      customEndpointItem={customEndpointItem}
      fileScanItem={fileScanItem}
      onSelect={onSectionChange ? handleSelectSection : undefined}
      showUtilityActions={showUtilityActions}
      canDebugger={canDebugger}
      permission={permission}
      showPermissionQuickPanel={showPermissionQuickPanel}
      isPermissionUpdatePending={isPermissionUpdatePending}
      onPermissionChange={handlePermissionChange}
    />
  )

  return (
    <div
      className="flex h-full min-h-0 w-full flex-1 flex-col bg-components-panel-bg max-md:h-auto max-md:min-h-full md:flex-row"
      style={sidebarWidthStyle}
    >
      {syncDocumentTitle && (
        <IntegrationsDocumentTitle title={`${sectionTitle} · ${integrationsTitle}`} />
      )}
      <div className="shrink-0 border-b border-divider-burn px-2 pb-2 md:hidden">
        <Drawer
          swipeDirection="left"
          open={navigationOpen}
          onOpenChange={(open) => setNavigationOpenedOn(open ? { section } : null)}
        >
          <DrawerTrigger render={<Button variant="secondary" className="max-w-full" />}>
            <span aria-hidden="true" className="i-ri-menu-line size-4 shrink-0" />
            <span className="truncate">
              {integrationsTitle}: {sectionTitle}
            </span>
          </DrawerTrigger>
          <DrawerPortal>
            <DrawerBackdrop className="fixed" />
            <DrawerViewport>
              <DrawerPopup className="data-[swipe-direction=left]:w-80 data-[swipe-direction=left]:max-w-full">
                <div className="flex shrink-0 items-center justify-between gap-2 px-3 py-2">
                  <DrawerTitle className="system-md-semibold">{integrationsTitle}</DrawerTitle>
                  <DrawerClose
                    render={
                      <IconButton
                        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                        size="lg"
                      >
                        <span aria-hidden="true" className="i-ri-close-line size-4" />
                      </IconButton>
                    }
                  />
                </div>
                <DrawerContent>{drawerSidebar}</DrawerContent>
              </DrawerPopup>
            </DrawerViewport>
          </DrawerPortal>
        </Drawer>
      </div>
      <IntegrationSidebar
        placement="inline"
        navigationTitleId={navigationTitleId}
        section={section}
        reserveInstallActionSlot={reserveInstallActionSlot}
        showInstallAction={showInstallAction}
        canInstallPlugin={canInstallPlugin}
        onSwitchToMarketplace={handleSwitchToMarketplace}
        isToolsExpanded={isToolsExpanded}
        onToolsOpenChange={handleToolsOpenChange}
        toolsNavItemClassName={toolsNavItemClassName}
        toolsNavItemContent={toolsNavItemContent}
        providerItem={providerItem}
        toolItems={toolItems}
        dataSourceItem={dataSourceItem}
        secondaryItems={secondaryItems}
        customEndpointItem={customEndpointItem}
        fileScanItem={fileScanItem}
        onSelect={onSectionChange ? handleSelectSection : undefined}
        showUtilityActions={showUtilityActions}
        canDebugger={canDebugger}
        permission={permission}
        showPermissionQuickPanel={showPermissionQuickPanel}
        isPermissionUpdatePending={isPermissionUpdatePending}
        onPermissionChange={handlePermissionChange}
      />
      <section className="flex min-w-0 flex-1 flex-col overflow-hidden max-md:overflow-visible">
        {useFillLayout ? (
          <div className="flex min-h-0 flex-1 flex-col overflow-hidden max-md:overflow-visible">
            <Suspense key={section} fallback={null}>
              <IntegrationSectionRenderer
                section={section}
                title={integrationHeader?.title ?? activeItem?.label}
                description={headerDescriptionWithLink}
                scrollAreaLabel={scrollAreaLabel}
                providerSearchText={providerSearchText}
                onProviderSearchTextChange={setProviderSearchText}
                onSwitchToMarketplace={handleSwitchToMarketplace}
                canInstallPlugin={canInstallPlugin}
                canDeletePlugin={canDeletePlugin}
                isInstallPermissionLoading={isReferenceSettingLoading}
                canUpdatePlugin={canUpdatePlugin}
                pluginCategoryToolbarAction={pluginSettingAction}
              />
            </Suspense>
          </div>
        ) : (
          <div
            aria-label={scrollAreaLabel}
            className="min-h-0 flex-1 overflow-y-auto overscroll-contain"
            role={scrollAreaLabel ? 'region' : undefined}
          >
            <Suspense key={section} fallback={null}>
              <IntegrationSectionRenderer
                section={section}
                title={integrationHeader?.title ?? activeItem?.label}
                description={headerDescriptionWithLink}
                providerSearchText={providerSearchText}
                onProviderSearchTextChange={setProviderSearchText}
                onSwitchToMarketplace={handleSwitchToMarketplace}
                canInstallPlugin={canInstallPlugin}
                canDeletePlugin={canDeletePlugin}
                isInstallPermissionLoading={isReferenceSettingLoading}
                canUpdatePlugin={canUpdatePlugin}
                pluginCategoryToolbarAction={pluginSettingAction}
              />
            </Suspense>
          </div>
        )}
      </section>
    </div>
  )
}
