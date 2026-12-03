'use client'

import type { ReactNode } from 'react'
import { useSuspenseQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FileDrop } from '@/app/components/base/file-drop'
import InstallFromLocalPackage from '@/app/components/plugins/install-plugin/install-from-local-package'
import InstallFromMarketplaceQuery from '@/app/components/plugins/install-plugin/install-from-marketplace-query'
import { PluginPageContextProvider } from '@/app/components/plugins/plugin-page/context-provider'
import PluginsPanel from '@/app/components/plugins/plugin-page/plugins-panel'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS } from '@/config'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'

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
  const { data: pluginInstallationPermission } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: (s) => s.plugin_installation_permission,
  })
  const supportsDropInstall = category === PluginCategoryEnum.tool
  const canDropLocalPackage =
    canInstall && supportsDropInstall && !pluginInstallationPermission.restrict_to_marketplace_only

  return (
    <FileDrop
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
      className="group/plugin-drop relative flex h-0 grow flex-col overflow-hidden bg-components-panel-bg"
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
      <div className="pointer-events-none absolute inset-0 m-0.5 hidden rounded-2xl border-2 border-dashed border-components-dropzone-border-accent bg-[rgba(21,90,239,0.14)] p-2 group-data-dragging/plugin-drop:block" />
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
    </FileDrop>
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
