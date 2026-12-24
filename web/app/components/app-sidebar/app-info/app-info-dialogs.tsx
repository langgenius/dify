import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { AlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import type { AppInfoDialogHandles, ExportPayload } from './app-info-dialog-handles'
import {
  AlertDialog,
  AlertDialogContent,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { useMutation, useSuspenseQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { AppMetadataForm } from '@/app/components/app/app-metadata'
import { DeleteAppForm } from '@/app/components/app/delete-app-form'
import { ExportSecretsSession } from '@/app/components/app/export-secrets-dialog'
import { SwitchAppDialogContent } from '@/app/components/app/switch-app-dialog'
import { useSwitchAppMutation } from '@/app/components/app/switch-app-dialog/use-switch-app-mutation'
import { useExportAppDsl } from '@/app/components/app/use-export-app-dsl'
import UpdateDSLModal from '@/app/components/workflow/update-dsl-modal'
import { toast } from '@/app/notifications'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { getRedirectionPath } from '@/utils/app-redirection'
import { getErrorMessage } from '@/utils/error-message'
import { ExportAppWarning } from './export-app-warning'

type AppInfoDialogsProps = {
  appDetail: AppDetailWithSite
  handles: AppInfoDialogHandles
}

export function AppInfoDialogs({ appDetail, handles }: AppInfoDialogsProps) {
  const editNameRef = useRef<HTMLInputElement>(null)
  const duplicateNameRef = useRef<HTMLInputElement>(null)
  const editPreparingRef = useRef(false)
  const duplicatePreparingRef = useRef(false)
  const { t } = useTranslation(['app'])
  const navigate = useNavigate()
  const { data: systemFeatures } = useSuspenseQuery(systemFeaturesQueryOptions())
  const edit = useMutation(
    consoleQuery.apps.byAppId.put.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const copy = useMutation(
    consoleQuery.apps.byAppId.copy.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const deletion = useMutation(
    consoleQuery.apps.byAppId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const switching = useSwitchAppMutation()
  const secretExport = useExportAppDsl()
  const [backupDialog] = useState(() => createAlertDialogHandle<ExportPayload>())
  const exportSession =
    (dialog: AlertDialogHandle<ExportPayload>) =>
    ({ payload }: { payload: ExportPayload | undefined }) => (
      <AlertDialogContent>
        {payload ? (
          <ExportSecretsSession
            envList={payload}
            isExporting={secretExport.isExporting}
            errorMessage={secretExport.errorMessage}
            onConfirm={async (includeSecret) => {
              if (secretExport.isExporting) return
              const result = await secretExport.exportAppDsl({
                appId: appDetail.id,
                appName: appDetail.name,
                includeSecret,
                feedback: 'dialog',
              })
              if (result.status === 'downloaded') dialog.close()
            }}
          />
        ) : (
          <ExportAppWarning
            appDetail={appDetail}
            onSecretsRequired={(envList) => {
              secretExport.reset()
              dialog.openWithPayload(envList)
            }}
            onExported={() => dialog.close()}
          />
        )}
      </AlertDialogContent>
    )
  return (
    <>
      <Dialog
        handle={handles.edit}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (
            !open &&
            (edit.isPending || editPreparingRef.current) &&
            details.reason !== 'imperative-action'
          )
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) edit.reset()
        }}
      >
        <DialogContent initialFocus={editNameRef}>
          <AppMetadataForm
            appDetail={appDetail}
            operation="edit"
            nameInputRef={editNameRef}
            isPending={edit.isPending}
            onPreparingChange={(preparing) => {
              editPreparingRef.current = preparing
            }}
            error={getErrorMessage(edit.error)}
            onSubmit={(body) => {
              if (edit.isPending) return
              edit.mutate(
                { params: { app_id: appDetail.id }, body },
                {
                  onSuccess: () => {
                    handles.edit.close()
                    void import('@/app/components/workflow/collaboration/core/websocket-manager')
                      .then(({ webSocketClient }) => {
                        webSocketClient.getSocket(appDetail.id)?.emit('collaboration_event', {
                          type: 'app_meta_update',
                          data: { timestamp: Date.now() },
                          timestamp: Date.now(),
                        })
                      })
                      .catch(() => {})
                  },
                },
              )
            }}
          />
        </DialogContent>
      </Dialog>
      <Dialog
        handle={handles.duplicate}
        onOpenChange={(open, details) => {
          if (
            !open &&
            (copy.isPending || duplicatePreparingRef.current) &&
            details.reason !== 'imperative-action'
          )
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) copy.reset()
        }}
      >
        <DialogContent initialFocus={duplicateNameRef}>
          <AppMetadataForm
            appDetail={appDetail}
            operation="duplicate"
            nameInputRef={duplicateNameRef}
            isPending={copy.isPending}
            onPreparingChange={(preparing) => {
              duplicatePreparingRef.current = preparing
            }}
            error={getErrorMessage(copy.error)}
            onSubmit={({ name, icon_type, icon, icon_background }) => {
              if (copy.isPending) return
              copy.mutate(
                {
                  params: { app_id: appDetail.id },
                  body: { name, icon_type, icon, icon_background },
                },
                {
                  onSuccess: (app) => {
                    if (!('mode' in app)) {
                      toast.error(t(($) => $['newApp.appCreateFailed']))
                      return
                    }
                    handles.duplicate.close()
                    void navigate(
                      getRedirectionPath(app, {
                        isRbacEnabled: systemFeatures.rbac_enabled,
                        isAppDeployEnabled: systemFeatures.enable_app_deploy,
                      }),
                      { replace: true },
                    )
                  },
                },
              )
            }}
          />
        </DialogContent>
      </Dialog>
      <Dialog
        handle={handles.switchApp}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && switching.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) switching.reset()
        }}
      >
        <SwitchAppDialogContent
          sourceApp={appDetail}
          isPending={switching.isPending}
          onSubmit={(body, removeOriginal) => {
            if (switching.isPending) return
            switching.mutate(
              { sourceApp: appDetail, body, removeOriginal },
              { onSuccess: () => handles.switchApp.close() },
            )
          }}
        />
      </Dialog>
      <AlertDialog
        handle={handles.delete}
        onOpenChange={(open, details) => {
          if (!open && deletion.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) deletion.reset()
        }}
      >
        <AlertDialogContent>
          <DeleteAppForm
            appName={appDetail.name}
            isPending={deletion.isPending}
            error={
              deletion.isError
                ? `${t(($) => $.appDeleteFailed)}: ${getErrorMessage(deletion.error) ?? ''}`
                : undefined
            }
            onSubmit={() => {
              if (deletion.isPending) return
              deletion.mutate(
                { params: { app_id: appDetail.id } },
                {
                  onSuccess: () => {
                    handles.delete.close()
                    toast.success(t(($) => $.appDeleted))
                    void navigate('/apps', { replace: true })
                  },
                },
              )
            }}
          />
        </AlertDialogContent>
      </AlertDialog>
      <UpdateDSLModal
        handle={handles.importDSL}
        appId={appDetail.id}
        appMode={appDetail.mode}
        onBackup={() => backupDialog.openWithPayload(null)}
      >
        <AlertDialog
          handle={backupDialog}
          onOpenChange={(open, details) => {
            if (!open && secretExport.isExporting && details.reason !== 'imperative-action')
              details.cancel()
          }}
          onOpenChangeComplete={(open) => {
            if (!open) secretExport.reset()
          }}
        >
          {exportSession(backupDialog)}
        </AlertDialog>
      </UpdateDSLModal>
      <AlertDialog
        handle={handles.export}
        onOpenChange={(open, details) => {
          if (!open && secretExport.isExporting && details.reason !== 'imperative-action')
            details.cancel()
        }}
        onOpenChangeComplete={(open) => {
          if (!open) secretExport.reset()
        }}
      >
        {exportSession(handles.export)}
      </AlertDialog>
    </>
  )
}
