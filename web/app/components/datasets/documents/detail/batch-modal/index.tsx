'use client'
import type { ChunkingMode, FileItem } from '@/models/datasets'
import { Button } from '@langgenius/dify-ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import CSVDownloader from './csv-downloader'
import CSVUploader from './csv-uploader'

type IBatchModalProps = {
  isShow: boolean
  docForm: ChunkingMode
  onCancel: () => void
  onConfirm: (file: FileItem) => void
}

type BatchModalContentProps = Omit<IBatchModalProps, 'isShow'>

const BatchModalContent = ({ docForm, onCancel, onConfirm }: BatchModalContentProps) => {
  const { t } = useTranslation(['datasetDocuments'])
  const [currentCSV, setCurrentCSV] = useState<FileItem>()
  const handleFile = (file?: FileItem) => setCurrentCSV(file)

  const handleSend = () => {
    if (!currentCSV) return
    onCancel()
    onConfirm(currentCSV)
  }

  return (
    <DialogContent className="w-130">
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['list.batchModal.title'], { ns: 'datasetDocuments' })}
        </DialogTitle>
        <DialogHeaderCloseButton
          aria-label={t(($) => $['list.batchModal.cancel'], { ns: 'datasetDocuments' })}
        />
      </DialogHeader>
      <DialogBody>
        <CSVUploader file={currentCSV} updateFile={handleFile} />
        <CSVDownloader docForm={docForm} />
      </DialogBody>
      <DialogFooter>
        <Button onClick={onCancel}>
          {t(($) => $['list.batchModal.cancel'], { ns: 'datasetDocuments' })}
        </Button>
        <Button
          variant="primary"
          onClick={handleSend}
          disabled={!currentCSV || !currentCSV.file || !currentCSV.file.id}
        >
          {t(($) => $['list.batchModal.run'], { ns: 'datasetDocuments' })}
        </Button>
      </DialogFooter>
    </DialogContent>
  )
}

const BatchModal = ({ isShow, docForm, onCancel, onConfirm }: IBatchModalProps) => {
  return (
    <Dialog open={isShow} onOpenChange={(open) => !open && onCancel()} disablePointerDismissal>
      {isShow ? (
        <BatchModalContent docForm={docForm} onCancel={onCancel} onConfirm={onConfirm} />
      ) : null}
    </Dialog>
  )
}

export default memo(BatchModal)
