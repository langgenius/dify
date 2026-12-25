import type {
  AppDetailWithSite,
  EnvironmentVariableItemResponse,
} from '@dify/contracts/api/console/apps/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { useWorkflowDslExport } from './use-workflow-dsl-export'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { useMutation } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { ExportSecretsDialogContent } from '@/app/components/app/export-secrets-dialog'
import UpdateDSLModal from '@/app/components/workflow/update-dsl-modal'
import { runWithCleanup } from '@/utils/run-with-cleanup'

export type WorkflowDslDialogHandles = {
  export: AlertDialogHandle<EnvironmentVariableItemResponse[]>
  import: DialogHandle<unknown>
}

type ExportSecretsAlertDialogProps = {
  handle: AlertDialogHandle<EnvironmentVariableItemResponse[]>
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
          <ExportSecretsDialogContent
            envList={payload}
            isExporting={isExporting}
            onConfirm={(includeSecret) => void handleConfirm(includeSecret)}
          />
        )
      }
    </AlertDialog>
  )
}

type WorkflowDslDialogsProps = {
  appId: string
  appMode: AppDetailWithSite['mode']
  handles: WorkflowDslDialogHandles
  onBackup: ReturnType<typeof useWorkflowDslExport>['exportDraft']
  onExport: ReturnType<typeof useWorkflowDslExport>['exportDSL']
  onImport?: () => void
}

export function WorkflowDslDialogs({
  appId,
  appMode,
  handles,
  onBackup,
  onExport,
  onImport,
}: WorkflowDslDialogsProps) {
  const [backupDialog] = useState(() =>
    createAlertDialogHandle<EnvironmentVariableItemResponse[]>(),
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
        appId={appId}
        appMode={appMode}
        onBackup={() => void handleBackup()}
        onImport={onImport}
      >
        <ExportSecretsAlertDialog handle={backupDialog} onExport={onExport} />
      </UpdateDSLModal>
      <ExportSecretsAlertDialog handle={handles.export} onExport={onExport} />
    </>
  )
}
