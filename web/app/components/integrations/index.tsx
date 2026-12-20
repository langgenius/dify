'use client'

import type { CSSProperties, ReactNode } from 'react'
import type { IntegrationSection } from './routes'
import type { DocPathWithoutLang } from '@/types/doc-paths'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { Suspense, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { TextLink } from '@/app/components/base/text-link'
import { UpdateSettingDialog } from '@/app/components/header/account-setting/update-setting-dialog'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useDocLink } from '@/context/i18n'
import { useMarketplace } from '@/features/marketplace/client'
import useDocumentTitle from '@/hooks/use-document-title'
import { useRouter } from '@/next/navigation'
import { IntegrationsDesktopSidebar } from './desktop-sidebar'
import { getPluginCategoryBySection, useIntegrationNav } from './hooks/use-integration-nav'
import { useIntegrationPermissions } from './hooks/use-integration-permissions'
import { useIntegrationSection } from './hooks/use-integration-section'
import { IntegrationsMobileBar } from './mobile-nav-bar'
import {
  buildIntegrationPath,
  buildMarketplaceUrlPathByIntegrationSection,
  toolCategoryBySection,
} from './routes'
import IntegrationSectionRenderer from './section-renderer'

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

export default function IntegrationsPage({
  onSectionChange,
  section: routeSection,
  syncDocumentTitle = false,
}: IntegrationsPageProps) {
  const { t } = useTranslation(['navigation', 'modelProvider'])
  const isAtLeastMd = useMediaQuery('(width >= 48rem)', { defaultMatches: true })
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
  const activeSectionLabel = activeItem?.label ?? sectionTitle
  const isToolSection = Boolean(toolCategoryBySection[section])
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
    if (onSectionChange) {
      onSectionChange(nextSection)
      return
    }

    router.push(buildIntegrationPath(nextSection))
  }

  return (
    <div
      className="flex h-full min-h-0 w-full flex-1 flex-col bg-components-panel-bg max-md:h-auto max-md:min-h-full md:flex-row"
      style={sidebarWidthStyle}
    >
      {syncDocumentTitle && (
        <IntegrationsDocumentTitle title={`${sectionTitle} · ${integrationsTitle}`} />
      )}
      <IntegrationsMobileBar
        activeSectionLabel={activeSectionLabel}
        canDebugger={canDebugger}
        canInstallPlugin={canInstallPlugin}
        customEndpointItem={customEndpointItem}
        dataSourceItem={dataSourceItem}
        fileScanItem={fileScanItem}
        installContextCategory={pluginSettingCategory}
        integrationsTitle={integrationsTitle}
        isAtLeastMd={isAtLeastMd}
        isPermissionUpdatePending={isPermissionUpdatePending}
        mountActions={!isAtLeastMd}
        onPermissionChange={handlePermissionChange}
        onSectionChange={onSectionChange}
        onSwitchToMarketplace={handleSwitchToMarketplace}
        permission={permission}
        providerItem={providerItem}
        secondaryItems={secondaryItems}
        section={section}
        showInstallAction={showInstallAction}
        showPermissionQuickPanel={showPermissionQuickPanel}
        showUtilityActions={showUtilityActions}
        toolItems={toolItems}
      />
      <IntegrationsDesktopSidebar
        canDebugger={canDebugger}
        canInstallPlugin={canInstallPlugin}
        customEndpointItem={customEndpointItem}
        dataSourceItem={dataSourceItem}
        fileScanItem={fileScanItem}
        installContextCategory={pluginSettingCategory}
        isPermissionUpdatePending={isPermissionUpdatePending}
        mountActions={isAtLeastMd}
        onPermissionChange={handlePermissionChange}
        onSectionChange={onSectionChange}
        onSwitchToMarketplace={handleSwitchToMarketplace}
        onToolsExpand={() => handleSelectSection('builtin')}
        permission={permission}
        providerItem={providerItem}
        reserveInstallActionSlot={reserveInstallActionSlot}
        secondaryItems={secondaryItems}
        section={section}
        showInstallAction={showInstallAction}
        showPermissionQuickPanel={showPermissionQuickPanel}
        showUtilityActions={showUtilityActions}
        toolItems={toolItems}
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
