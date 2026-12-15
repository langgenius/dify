'use client'

import type { ReactNode } from 'react'
import { noop } from 'es-toolkit/function'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PageFileDrop } from '@/app/components/base/page-file-drop'
import InstallFromLocalPackage from '@/app/components/plugins/install-plugin/install-from-local-package'
import InstallFromMarketplaceQuery from '@/app/components/plugins/install-plugin/install-from-marketplace-query'
import { PluginPageContextProvider } from '@/app/components/plugins/plugin-page/context-provider'
import { usePluginInstallAccess } from '@/app/components/plugins/plugin-page/install-sources'
import PluginsPanel from '@/app/components/plugins/plugin-page/plugins-panel'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS } from '@/config'

type PluginCategoryPageProps = {
  canInstall?: boolean
  canDeletePlugin?: boolean
  isInstallPermissionLoading?: boolean
  canUpdatePlugin?: boolean
  category: PluginCategoryEnum
  layout?: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
  onSwitchToMarketplace?: () => void
  toolbarAction?: ReactNode
}

const PluginCategoryPageContent = ({
  canInstall = true,
  canDeletePlugin = true,
  isInstallPermissionLoading = false,
  canUpdatePlugin = true,
  category,
  layout,
  onSwitchToMarketplace,
  toolbarAction,
}: PluginCategoryPageProps) => {
  const { t } = useTranslation(['datasetCreation'])
  const [currentFile, setCurrentFile] = useState<File | null>(null)
  const [retainedFile, setRetainedFile] = useState<File | null>(null)
  if (currentFile && currentFile !== retainedFile) setRetainedFile(currentFile)
  const { local: canInstallLocal } = usePluginInstallAccess()
  const canDropLocalPackage = canInstall && category === PluginCategoryEnum.tool && canInstallLocal

  return (
    <PageFileDrop
      accept={SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS}
      disabled={!canDropLocalPackage}
      onFileSelect={setCurrentFile}
      onFilesReject={(rejections) => {
        toast.error(
          rejections.some(({ reason }) => reason === 'count')
            ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
            : t(($) => $['stepOne.uploader.validation.typeError'], { ns: 'datasetCreation' }),
        )
      }}
      className="flex h-0 grow flex-col overflow-hidden bg-components-panel-bg"
    >
      <PluginsPanel
        canInstall={canInstall}
        canDeletePlugin={canDeletePlugin}
        canUpdatePlugin={canUpdatePlugin}
        contentInset="compact"
        fixedCategory={category}
        layout={layout}
        onSwitchToMarketplace={onSwitchToMarketplace}
        toolbarAction={toolbarAction}
      />
      {retainedFile && (
        <InstallFromLocalPackage
          open={Boolean(currentFile)}
          file={retainedFile}
          installContextCategory={category}
          onClose={() => setCurrentFile(null)}
          onSuccess={noop}
        />
      )}
      <InstallFromMarketplaceQuery
        canInstallPlugin={canInstall}
        isPermissionLoading={isInstallPermissionLoading}
        installContextCategory={category}
      />
    </PageFileDrop>
  )
}

const PluginCategoryPage = ({
  canInstall = true,
  canDeletePlugin = true,
  isInstallPermissionLoading = false,
  canUpdatePlugin = true,
  category,
  layout,
  onSwitchToMarketplace,
  toolbarAction,
}: PluginCategoryPageProps) => {
  const initialFilters = useMemo(
    () => ({
      categories: [category],
      tags: [],
      searchQuery: '',
    }),
    [category],
  )

  return (
    <PluginPageContextProvider key={category} initialFilters={initialFilters}>
      <PluginCategoryPageContent
        canInstall={canInstall}
        canDeletePlugin={canDeletePlugin}
        isInstallPermissionLoading={isInstallPermissionLoading}
        canUpdatePlugin={canUpdatePlugin}
        category={category}
        layout={layout}
        onSwitchToMarketplace={onSwitchToMarketplace}
        toolbarAction={toolbarAction}
      />
    </PluginPageContextProvider>
  )
}

export default PluginCategoryPage
