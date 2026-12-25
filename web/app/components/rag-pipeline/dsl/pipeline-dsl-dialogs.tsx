import type { WorkflowEnvironmentVariableResponse } from '@dify/contracts/api/console/rag/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { usePipelineDslExport } from './use-pipeline-dsl-export'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import UpdateDSLModal from '../components/update-dsl-modal'
import { PipelineExportConfirmContent } from './export-secrets-dialog-content'

export type PipelineDslDialogHandles = {
  export: AlertDialogHandle<WorkflowEnvironmentVariableResponse[]>
  import: DialogHandle<unknown>
}

type ExportSecretsAlertDialogProps = {
  handle: AlertDialogHandle<WorkflowEnvironmentVariableResponse[]>
  onExport: (includeSecret: boolean) => Promise<boolean>
}

function ExportSecretsAlertDialog({ handle, onExport }: ExportSecretsAlertDialogProps) {
  const isSubmittingRef = useRef(false)
  const { mutateAsync: exportWithSecrets, isPending: isExporting } = useMutation({
    meta: { errorToast: false },
    mutationFn: onExport,
  })

  const handleConfirm = async (includeSecret: boolean) => {
    if (isSubmittingRef.current) return
    isSubmittingRef.current = true
    await runWithCleanup(
      async () => {
        const exported = await exportWithSecrets(includeSecret)
        if (exported) handle.close()
      },
      () => {
        isSubmittingRef.current = false
      },
    )
  }

  return (
    <AlertDialog
      handle={handle}
      onOpenChange={(open, details) => {
        if (
          !open &&
          (isExporting || isSubmittingRef.current) &&
          details.reason !== 'imperative-action'
        )
          details.cancel()
      }}
    >
      {({ payload }) =>
        payload && (
          <PipelineExportConfirmContent
            envList={payload}
            isExporting={isExporting}
            onConfirm={(includeSecret) => void handleConfirm(includeSecret)}
          />
        )
      }
    </AlertDialog>
  )
}

type PipelineDslDialogsProps = {
  handles: PipelineDslDialogHandles
  onBackup: ReturnType<typeof usePipelineDslExport>['exportDraft']
  onExport: ReturnType<typeof usePipelineDslExport>['exportDSL']
  onImport?: () => void
}

export function PipelineDslDialogs({
  handles,
  onBackup,
  onExport,
  onImport,
}: PipelineDslDialogsProps) {
  const [backupDialog] = useState(() =>
    createAlertDialogHandle<WorkflowEnvironmentVariableResponse[]>(),
  )

  const handleBackup = async () => {
    const result = await onBackup()
    if (result.status !== 'confirmation-required') return
    const dialog = handles.import.isOpen ? backupDialog : handles.export
    dialog.openWithPayload(result.secretEnvList)
  }

  return (
    <>
      <UpdateDSLModal
        handle={handles.import}
        onBackup={() => void handleBackup()}
        onImport={onImport}
      >
        <ExportSecretsAlertDialog handle={backupDialog} onExport={onExport} />
      </UpdateDSLModal>
      <ExportSecretsAlertDialog handle={handles.export} onExport={onExport} />
    </>
  )
}
