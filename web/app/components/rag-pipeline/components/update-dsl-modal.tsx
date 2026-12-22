'use client'

import type { DialogActions, DialogProps } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { Alert, AlertActions, AlertTitle } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { memo, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { Uploader } from '@/features/dsl-import/uploader'
import { useUpdateDSLModal } from '../hooks/use-update-dsl-modal'
import VersionMismatchModal from './version-mismatch-modal'

type UpdateDSLModalProps = Pick<DialogProps, 'handle' | 'open' | 'onOpenChange'> & {
  children?: ReactNode
  onBackup: () => void
  onImport?: () => void
}

const UpdateDSLModal = ({
  handle,
  open,
  onOpenChange,
  children,
  onBackup,
  onImport,
}: UpdateDSLModalProps) => {
  const actionsRef = useRef<DialogActions>(null)
  const { t } = useTranslation(['app', 'common', 'workflow'])
  const closeDialog = useCallback(() => {
    actionsRef.current?.close()
  }, [])
  const {
    currentFile,
    handleFile,
    showErrorModal,
    setShowErrorModal,
    loading,
    versions,
    handleImport,
    onUpdateDSLConfirm,
    reset,
  } = useUpdateDSLModal({ onCancel: closeDialog, onImport })

  return (
    <Dialog
      actionsRef={actionsRef}
      handle={handle}
      open={open}
      onOpenChange={(nextOpen, details) => {
        if (!nextOpen && loading && details.reason !== 'imperative-action') details.cancel()
        else onOpenChange?.(nextOpen, details)
      }}
      onOpenChangeComplete={(nextOpen) => {
        if (!nextOpen) reset()
      }}
    >
      <DialogContent className="w-120">
        <DialogHeader>
          <DialogTitle>{t(($) => $['common.importDSL'], { ns: 'workflow' })}</DialogTitle>
          <DialogHeaderCloseButton
            aria-label={t(($) => $['operation.close'], { ns: 'common' })}
            disabled={loading}
          />
        </DialogHeader>
        <DialogBody>
          <Alert type="warning" className="mb-2">
            <AlertTitle className="whitespace-pre-line">
              {t(($) => $['common.importDSLTip'], { ns: 'workflow' })}
            </AlertTitle>
            <AlertActions>
              <Button type="button" size="sm" disabled={loading} onClick={onBackup}>
                <span aria-hidden="true" className="i-ri-file-download-line size-3.5" />
                {t(($) => $['common.backupCurrentDraft'], { ns: 'workflow' })}
              </Button>
            </AlertActions>
          </Alert>
          <div>
            <div className="pt-2 system-md-semibold text-text-primary">
              {t(($) => $['common.chooseDSL'], { ns: 'workflow' })}
            </div>
            <div className="flex w-full flex-col items-start justify-center gap-4 self-stretch py-4">
              <Uploader
                file={currentFile}
                updateFile={handleFile}
                disabled={loading}
                className="mt-0! w-full"
                importType="pipeline"
              />
            </div>
          </div>
        </DialogBody>
        <DialogFooter>
          <DialogClose disabled={loading} render={<Button type="button" />}>
            {t(($) => $['newApp.Cancel'], { ns: 'app' })}
          </DialogClose>
          <Button
            disabled={!currentFile || loading}
            variant="primary"
            tone="destructive"
            onClick={handleImport}
            loading={loading}
          >
            {t(($) => $['common.overwriteAndImport'], { ns: 'workflow' })}
          </Button>
        </DialogFooter>
        {children}
        <VersionMismatchModal
          isShow={showErrorModal}
          versions={versions}
          onClose={() => {
            setShowErrorModal(false)
            closeDialog()
          }}
          onConfirm={onUpdateDSLConfirm}
        />
      </DialogContent>
    </Dialog>
  )
}

export default memo(UpdateDSLModal)
