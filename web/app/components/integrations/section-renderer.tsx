import type { ReactNode } from 'react'
import type { IntegrationSection } from './routes'
import type { PluginPageCategory } from '@/app/components/plugins/plugin-page/category-marketplace'
import { ApiBasedExtensionPage } from '@/app/components/header/account-setting/api-based-extension-page'
import DataSourcePage from '@/app/components/header/account-setting/data-source-page-new'
import ModelProviderPage from '@/app/components/header/account-setting/model-provider-page'
import InstallFromMarketplaceQuery from '@/app/components/plugins/install-plugin/install-from-marketplace-query'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import {
  toolsContentFrameClassNames,
  toolsContentInsetClassNames,
} from '@/app/components/tools/content-inset'
import { MCPList } from '@/app/components/tools/mcp'
import { FileScanProvidersPage } from '@/features/file-scan/scanner-page'
import { IntegrationPageHeader } from './page-header'
import PluginCategoryPage from './plugin-category-page'
import { IntegrationSectionLayout } from './section-layout'
import { ToolProviderList } from './tool-provider-list'

type IntegrationSectionRendererProps = {
  description?: ReactNode
  onProviderSearchTextChange: (value: string) => void
  pluginCategoryToolbarAction?: ReactNode
  providerSearchText: string
  scrollAreaLabel?: string
  section: IntegrationSection
  title?: ReactNode
}

const IntegrationSectionRenderer = ({
  description,
  onProviderSearchTextChange,
  pluginCategoryToolbarAction,
  providerSearchText,
  scrollAreaLabel,
  section,
  title,
}: IntegrationSectionRendererProps) => {
  const compactFrameClassName = `${toolsContentFrameClassNames.compact} ${toolsContentInsetClassNames.compact}`
  const renderHeader = (toolbar?: ReactNode, heading?: ReactNode) => (
    <IntegrationPageHeader
      align="start"
      title={heading ?? title}
      description={heading ? undefined : description}
      descriptionClassName="system-xs-regular"
      frameClassName={compactFrameClassName}
      toolbar={toolbar}
    />
  )
  const renderScrollBody = (body: ReactNode) => (
    <IntegrationSectionLayout
      label={scrollAreaLabel}
      bodyClassName={`${compactFrameClassName} pt-1`}
    >
      {body}
    </IntegrationSectionLayout>
  )
  const renderScrollableLayout = ({
    body,
    toolbar,
    heading,
  }: {
    body: ReactNode
    toolbar: ReactNode
    heading?: ReactNode
  }) => (
    <>
      {renderHeader(toolbar, heading)}
      {renderScrollBody(body)}
    </>
  )
  const renderDirectLayout = ({ body, toolbar }: { body: ReactNode; toolbar: ReactNode }) => (
    <>
      {renderHeader(toolbar)}
      {body}
    </>
  )
  const renderPluginCategoryPage = (category: PluginPageCategory) => (
    <PluginCategoryPage
      category={category}
      layout={renderDirectLayout}
      toolbarAction={pluginCategoryToolbarAction}
    />
  )
  const renderMarketplaceInstallQuery = (category: PluginCategoryEnum) => (
    <InstallFromMarketplaceQuery installContextCategory={category} />
  )

  switch (section) {
    case 'provider':
      return (
        <>
          <ModelProviderPage
            layout={renderScrollableLayout}
            searchText={providerSearchText}
            onSearchTextChange={onProviderSearchTextChange}
          />
          {renderMarketplaceInstallQuery(PluginCategoryEnum.model)}
        </>
      )
    case 'builtin':
      return renderPluginCategoryPage(PluginCategoryEnum.tool)
    case 'mcp':
      return <MCPList layout={renderDirectLayout} />
    case 'custom-tool':
      return <ToolProviderList category="api" layout={renderDirectLayout} />
    case 'workflow-tool':
      return <ToolProviderList category="workflow" layout={renderDirectLayout} />
    case 'data-source':
      return (
        <>
          <DataSourcePage layout={renderScrollableLayout} />
          {renderMarketplaceInstallQuery(PluginCategoryEnum.datasource)}
        </>
      )
    case 'custom-endpoint':
      return <ApiBasedExtensionPage layout={renderScrollableLayout} />
    case 'file-scan':
      return <FileScanProvidersPage layout={renderScrollableLayout} />
    case 'trigger':
      return renderPluginCategoryPage(PluginCategoryEnum.trigger)
    case 'agent-strategy':
      return renderPluginCategoryPage(PluginCategoryEnum.agent)
    case 'extension':
      return renderPluginCategoryPage(PluginCategoryEnum.extension)
    default:
      return null
  }
}

export default IntegrationSectionRenderer
