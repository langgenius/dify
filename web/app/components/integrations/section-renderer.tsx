'use client'

import type { ReactNode } from 'react'
import type { IntegrationSection } from './routes'
import { ApiBasedExtensionPage } from '@/app/components/header/account-setting/api-based-extension-page'
import DataSourcePage from '@/app/components/header/account-setting/data-source-page-new'
import ModelProviderPage from '@/app/components/header/account-setting/model-provider-page'
import InstallFromMarketplaceQuery from '@/app/components/plugins/install-plugin/install-from-marketplace-query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import {
  toolsContentFrameClassNames,
  toolsContentInsetClassNames,
} from '@/app/components/tools/content-inset'
import { FileScanProvidersPage } from '@/features/file-scan/scanner-page'
import { IntegrationPageHeader } from './page-header'
import PluginCategoryPage from './plugin-category-page'
import { IntegrationSectionLayout } from './section-layout'
import ToolProviderList from './tool-provider-list'

type IntegrationSectionRendererProps = {
  canInstallPlugin?: boolean
  canDeletePlugin?: boolean
  isInstallPermissionLoading?: boolean
  canUpdatePlugin?: boolean
  description?: ReactNode
  onProviderSearchTextChange: (value: string) => void
  onSwitchToMarketplace?: () => void
  pluginCategoryToolbarAction?: ReactNode
  providerSearchText: string
  scrollAreaLabel?: string
  section: IntegrationSection
  title?: ReactNode
}

type SectionHeaderProps = {
  title?: ReactNode
  description?: ReactNode
  frameClassName: string
  toolbar?: ReactNode
}

const SectionHeader = ({ title, description, frameClassName, toolbar }: SectionHeaderProps) => (
  <IntegrationPageHeader
    align="start"
    title={title}
    description={description}
    descriptionClassName="system-xs-regular"
    frameClassName={frameClassName}
    toolbar={toolbar}
  />
)

type SectionScrollBodyProps = {
  label?: string
  bodyClassName: string
  children: ReactNode
}

const SectionScrollBody = ({ label, bodyClassName, children }: SectionScrollBodyProps) => (
  <IntegrationSectionLayout label={label} bodyClassName={bodyClassName}>
    {children}
  </IntegrationSectionLayout>
)

type PluginCategorySectionProps = {
  category: PluginCategoryEnum
  canInstall: boolean
  canDeletePlugin: boolean
  isInstallPermissionLoading: boolean
  canUpdatePlugin: boolean
  onSwitchToMarketplace?: () => void
  toolbarAction?: ReactNode
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

const PluginCategorySection = ({
  category,
  canInstall,
  canDeletePlugin,
  isInstallPermissionLoading,
  canUpdatePlugin,
  onSwitchToMarketplace,
  toolbarAction,
  layout,
}: PluginCategorySectionProps) => (
  <PluginCategoryPage
    canInstall={canInstall}
    canDeletePlugin={canDeletePlugin}
    isInstallPermissionLoading={isInstallPermissionLoading}
    canUpdatePlugin={canUpdatePlugin}
    category={category}
    layout={layout}
    onSwitchToMarketplace={onSwitchToMarketplace}
    toolbarAction={toolbarAction}
  />
)

type MarketplaceInstallSectionProps = {
  category: PluginCategoryEnum
  canInstallPlugin: boolean
  isPermissionLoading: boolean
}

const MarketplaceInstallSection = ({
  category,
  canInstallPlugin,
  isPermissionLoading,
}: MarketplaceInstallSectionProps) => (
  <InstallFromMarketplaceQuery
    canInstallPlugin={canInstallPlugin}
    isPermissionLoading={isPermissionLoading}
    installContextCategory={category}
  />
)
const IntegrationSectionRenderer = ({
  canInstallPlugin = true,
  canDeletePlugin = true,
  isInstallPermissionLoading = false,
  canUpdatePlugin = true,
  description,
  onProviderSearchTextChange,
  onSwitchToMarketplace,
  pluginCategoryToolbarAction,
  providerSearchText,
  scrollAreaLabel,
  section,
  title,
}: IntegrationSectionRendererProps) => {
  const compactFrameClassName = `${toolsContentFrameClassNames.compact} ${toolsContentInsetClassNames.compact}`
  const renderScrollableLayout = ({ body, toolbar }: { body: ReactNode; toolbar: ReactNode }) => (
    <>
      <SectionHeader
        title={title}
        description={description}
        frameClassName={compactFrameClassName}
        toolbar={toolbar}
      />
      <SectionScrollBody label={scrollAreaLabel} bodyClassName={`${compactFrameClassName} pt-1`}>
        {body}
      </SectionScrollBody>
    </>
  )
  const renderDirectLayout = ({ body, toolbar }: { body: ReactNode; toolbar: ReactNode }) => (
    <>
      <SectionHeader
        title={title}
        description={description}
        frameClassName={compactFrameClassName}
        toolbar={toolbar}
      />
      {body}
    </>
  )

  switch (section) {
    case 'provider':
      return (
        <>
          <ModelProviderPage
            layout={renderScrollableLayout}
            onOpenMarketplace={onSwitchToMarketplace}
            searchText={providerSearchText}
            stickyToolbar
            onSearchTextChange={onProviderSearchTextChange}
          />
          <MarketplaceInstallSection
            category={PluginCategoryEnum.model}
            canInstallPlugin={canInstallPlugin}
            isPermissionLoading={isInstallPermissionLoading}
          />
        </>
      )
    case 'builtin':
      return (
        <PluginCategorySection
          category={PluginCategoryEnum.tool}
          canInstall={canInstallPlugin}
          canDeletePlugin={canDeletePlugin}
          isInstallPermissionLoading={isInstallPermissionLoading}
          canUpdatePlugin={canUpdatePlugin}
          onSwitchToMarketplace={onSwitchToMarketplace}
          toolbarAction={pluginCategoryToolbarAction}
          layout={renderDirectLayout}
        />
      )
    case 'mcp':
      return <ToolProviderList category="mcp" contentInset="compact" layout={renderDirectLayout} />
    case 'custom-tool':
      return <ToolProviderList category="api" contentInset="compact" layout={renderDirectLayout} />
    case 'workflow-tool':
      return (
        <ToolProviderList category="workflow" contentInset="compact" layout={renderDirectLayout} />
      )
    case 'data-source':
      return (
        <>
          <DataSourcePage
            stickyToolbar
            layout={renderScrollableLayout}
            onOpenMarketplace={onSwitchToMarketplace}
          />
          <MarketplaceInstallSection
            category={PluginCategoryEnum.datasource}
            canInstallPlugin={canInstallPlugin}
            isPermissionLoading={isInstallPermissionLoading}
          />
        </>
      )
    case 'custom-endpoint':
      return <ApiBasedExtensionPage layout={renderScrollableLayout} />
    case 'file-scan':
      return <FileScanProvidersPage layout={renderScrollableLayout} />
    case 'trigger':
      return (
        <PluginCategorySection
          category={PluginCategoryEnum.trigger}
          canInstall={canInstallPlugin}
          canDeletePlugin={canDeletePlugin}
          isInstallPermissionLoading={isInstallPermissionLoading}
          canUpdatePlugin={canUpdatePlugin}
          onSwitchToMarketplace={onSwitchToMarketplace}
          toolbarAction={pluginCategoryToolbarAction}
          layout={renderDirectLayout}
        />
      )
    case 'agent-strategy':
      return (
        <PluginCategorySection
          category={PluginCategoryEnum.agent}
          canInstall={canInstallPlugin}
          canDeletePlugin={canDeletePlugin}
          isInstallPermissionLoading={isInstallPermissionLoading}
          canUpdatePlugin={canUpdatePlugin}
          onSwitchToMarketplace={onSwitchToMarketplace}
          toolbarAction={pluginCategoryToolbarAction}
          layout={renderDirectLayout}
        />
      )
    case 'extension':
      return (
        <PluginCategorySection
          category={PluginCategoryEnum.extension}
          canInstall={canInstallPlugin}
          canDeletePlugin={canDeletePlugin}
          isInstallPermissionLoading={isInstallPermissionLoading}
          canUpdatePlugin={canUpdatePlugin}
          onSwitchToMarketplace={onSwitchToMarketplace}
          toolbarAction={pluginCategoryToolbarAction}
          layout={renderDirectLayout}
        />
      )
    default:
      return null
  }
}

export default IntegrationSectionRenderer
