import type { ExportSecretEnvironmentVariable } from '@/app/components/workflow/export-secret-env-event'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { memo, useState } from 'react'
import { isExportSecretEnvironmentEvent } from '@/app/components/workflow/export-secret-env-event'
import { useHooksStore } from '@/app/components/workflow/hooks-store/store'
import { useDSL } from '@/app/components/workflow/hooks/use-DSL'
import { usePanelInteractions } from '@/app/components/workflow/hooks/use-panel-interactions'
import PluginDependency from '@/app/components/workflow/plugin-dependency'
import { useStore } from '@/app/components/workflow/store/workflow'
import { useEventEmitterSubscription } from '@/context/event-emitter'
import { useRagPipelineSearch } from '../hooks/use-rag-pipeline-search'
import { PipelineExportConfirmContent } from './export-confirm-modal'
import PublishToast from './publish-toast'
import RagPipelineHeader from './rag-pipeline-header'
import UpdateDSLModal from './update-dsl-modal'

const RagPipelineChildren = () => {
  const [backupDialog] = useState(() =>
    createAlertDialogHandle<ExportSecretEnvironmentVariable[]>(),
  )
  const [exportDialog] = useState(() =>
    createAlertDialogHandle<ExportSecretEnvironmentVariable[]>(),
  )
  const showImportDSLModal = useStore((s) => s.showImportDSLModal)
  const setShowImportDSLModal = useStore((s) => s.setShowImportDSLModal)
  const canImportExportDSL = useHooksStore((s) => s.accessControl.canImportExportDSL)
  const { handlePaneContextmenuCancel } = usePanelInteractions()
  const { exportCheck, handleExportDSL, isExporting } = useDSL()

  // Initialize RAG pipeline search functionality
  useRagPipelineSearch()

  useEventEmitterSubscription((event) => {
    if (!isExportSecretEnvironmentEvent(event)) return
    const dialog = showImportDSLModal ? backupDialog : exportDialog
    dialog.openWithPayload(event.payload.data)
  })

  const confirmExport = async (dialog: typeof exportDialog, includeSecret: boolean) => {
    if (isExporting) return
    if (await handleExportDSL?.(includeSecret)) dialog.close()
  }

  return (
    <>
      <PluginDependency />
      {canImportExportDSL && showImportDSLModal && (
        <UpdateDSLModal
          onCancel={() => setShowImportDSLModal(false)}
          onBackup={exportCheck!}
          onImport={handlePaneContextmenuCancel}
        >
          <AlertDialog
            handle={backupDialog}
            onOpenChange={(open, details) => {
              if (!open && isExporting && details.reason !== 'imperative-action') details.cancel()
            }}
          >
            {({ payload }) =>
              payload && (
                <PipelineExportConfirmContent
                  envList={payload}
                  isExporting={isExporting}
                  onConfirm={(includeSecret) => void confirmExport(backupDialog, includeSecret)}
                />
              )
            }
          </AlertDialog>
        </UpdateDSLModal>
      )}
      {canImportExportDSL && (
        <AlertDialog
          handle={exportDialog}
          onOpenChange={(open, details) => {
            if (!open && isExporting && details.reason !== 'imperative-action') details.cancel()
          }}
        >
          {({ payload }) =>
            payload && (
              <PipelineExportConfirmContent
                envList={payload}
                isExporting={isExporting}
                onConfirm={(includeSecret) => void confirmExport(exportDialog, includeSecret)}
              />
            )
          }
        </AlertDialog>
      )}
      <RagPipelineHeader />
      <PublishToast />
    </>
  )
}

export default memo(RagPipelineChildren)
