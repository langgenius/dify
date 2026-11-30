'use client'

import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useId, useState } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import { formatFileSize } from '@/utils/format'

export function ImportSkillDialogForm({
  importing,
  onImport,
}: {
  importing: boolean
  onImport: (file: File) => void
}) {
  const { t } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const descriptionId = useId()
  const errorId = useId()
  const [file, setFile] = useState<File>()
  const [invalidFile, setInvalidFile] = useState(false)

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (file && !importing) onImport(file)
      }}
    >
      <DialogHeader>
        <DialogTitle>{t(($) => $['skillManagement.importDialog.title'])}</DialogTitle>
        <DialogHeaderCloseButton
          aria-label={tCommon(($) => $['operation.close'])}
          disabled={importing}
        />
      </DialogHeader>
      <DialogBody>
        <FileDrop
          accept=".zip,.skill,application/zip"
          disabled={importing}
          onFileSelect={(selectedFile) => {
            setFile(selectedFile)
            setInvalidFile(false)
          }}
          onFilesReject={() => {
            setFile(undefined)
            setInvalidFile(true)
          }}
          role="group"
          aria-label={t(($) => $['skillManagement.importDialog.title'])}
          className="flex min-h-34 flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-components-dropzone-border-alt bg-components-dropzone-bg-alt px-5 py-4 data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
        >
          <span aria-hidden className="i-ri-file-zip-line size-8 shrink-0 text-text-quaternary" />
          {file ? (
            <div className="flex w-full items-center justify-center gap-3">
              <div className="min-w-0 text-center">
                <p className="system-sm-medium wrap-anywhere text-text-secondary">{file.name}</p>
                <p className="system-xs-regular text-text-tertiary">{formatFileSize(file.size)}</p>
              </div>
              <IconButton
                aria-label={tCommon(($) => $['operation.remove'])}
                disabled={importing}
                onClick={() => setFile(undefined)}
              >
                <span aria-hidden className="i-ri-close-line size-4" />
              </IconButton>
            </div>
          ) : (
            <p className="text-center system-md-medium text-text-secondary">
              <Trans
                ns="skill"
                i18nKey={($) => $['skillManagement.importDialog.dropzone']}
                components={{
                  browse: (
                    <FileDropTrigger
                      aria-describedby={invalidFile ? `${descriptionId} ${errorId}` : descriptionId}
                      className="rounded-sm text-text-accent focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden disabled:cursor-not-allowed"
                    />
                  ),
                }}
              />
            </p>
          )}
          <DialogDescription
            id={descriptionId}
            // oxlint-disable-next-line shadcn/no-restyle -- Description is centred under the upload drop zone.
            className="text-center"
          >
            {t(($) => $['skillManagement.importDialog.description'])}
          </DialogDescription>
        </FileDrop>
        {invalidFile && (
          <p id={errorId} role="alert" className="mt-2 system-xs-regular text-text-destructive">
            {t(($) => $['skillManagement.importDialog.invalidFile'])}
          </p>
        )}
      </DialogBody>
      <DialogFooter>
        <DialogClose disabled={importing} render={<Button />}>
          {tCommon(($) => $['operation.cancel'])}
        </DialogClose>
        <Button type="submit" variant="primary" disabled={!file} loading={importing}>
          {t(($) => $['skillManagement.import'])}
        </Button>
      </DialogFooter>
    </form>
  )
}
