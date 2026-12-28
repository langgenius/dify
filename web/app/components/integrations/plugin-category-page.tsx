import type { ReactNode } from 'react'
import type { PluginPageCategory } from '@/app/components/plugins/plugin-page/category-marketplace'
import type { UpdatePluginPayload } from '@/app/components/plugins/types'
import { createDialogHandle } from '@langgenius/dify-ui/dialog'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PageFileDrop } from '@/app/components/base/page-file-drop'
import { GitHubInstallDialog } from '@/app/components/plugins/install-plugin/install-from-github/dialog'
import { LocalPackageInstallDialog } from '@/app/components/plugins/install-plugin/install-from-local-package'
import InstallFromMarketplaceQuery from '@/app/components/plugins/install-plugin/install-from-marketplace-query'
import { usePluginAccess } from '@/app/components/plugins/plugin-access'
import { usePluginInstallAccess } from '@/app/components/plugins/plugin-page/install-sources'
import PluginsPanel from '@/app/components/plugins/plugin-page/plugins-panel'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { toast } from '@/app/notifications'
import { SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS } from '@/config'

type PluginCategoryPageProps = {
  category: PluginPageCategory
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
  toolbarAction?: ReactNode
}

const PluginCategoryPage = ({ category, layout, toolbarAction }: PluginCategoryPageProps) => {
  const { t } = useTranslation(['datasetCreation'])
  const [githubDialog] = useState(() => createDialogHandle<UpdatePluginPayload>())
  const [localPackageDialog] = useState(() => createDialogHandle<File>())
  const { canInstall } = usePluginAccess()
  const { local: canInstallLocal } = usePluginInstallAccess()
  const canDropLocalPackage = canInstall && category === PluginCategoryEnum.tool && canInstallLocal

  return (
    <PageFileDrop
      accept={SUPPORT_INSTALL_LOCAL_FILE_EXTENSIONS}
      disabled={!canDropLocalPackage}
      onFileSelect={(file) => localPackageDialog.openWithPayload(file)}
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
        category={category}
        githubDialog={githubDialog}
        layout={layout}
        localPackageDialog={localPackageDialog}
        toolbarAction={toolbarAction}
      />
      <GitHubInstallDialog handle={githubDialog} installContextCategory={category} />
      <LocalPackageInstallDialog handle={localPackageDialog} installContextCategory={category} />
      <InstallFromMarketplaceQuery installContextCategory={category} />
    </PageFileDrop>
  )
}

export default PluginCategoryPage
