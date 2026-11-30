'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { readString } from 'react-papaparse'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import { toast } from '@/app/notifications'

type Props = Readonly<{
  onParsed: (data: string[][]) => void
}>

const CSVReader: FC<Props> = ({ onParsed }) => {
  const { t } = useTranslation(['share', 'common'])
  const [acceptedFile, setAcceptedFile] = useState<File>()

  useEffect(() => {
    const keepFileOnPage = (event: DragEvent) => {
      if (event.dataTransfer?.types.includes('Files')) event.preventDefault()
    }
    document.addEventListener('dragover', keepFileOnPage)
    document.addEventListener('drop', keepFileOnPage)
    return () => {
      document.removeEventListener('dragover', keepFileOnPage)
      document.removeEventListener('drop', keepFileOnPage)
    }
  }, [])

  const handleFileSelect = (file: File) => {
    setAcceptedFile(file)
    const reader = new FileReader()
    reader.addEventListener('load', () => {
      readString<string[]>(String(reader.result), {
        complete: (results) => onParsed(results.data),
      })
    })
    reader.readAsText(file, 'utf-8')
  }

  return (
    <FileDrop
      accept="text/csv, .csv, application/vnd.ms-excel"
      multiple
      maxFiles={1}
      onFilesSelect={([file]) => handleFileSelect(file!)}
      onFilesReject={(rejections) => {
        if (rejections.some(({ reason }) => reason === 'type'))
          toast.error(t(($) => $['fileUploader.fileExtensionNotSupport'], { ns: 'common' }))
      }}
      className={cn(
        'flex h-20 items-center rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg system-sm-regular',
        acceptedFile &&
          'border-solid border-components-panel-border bg-components-panel-on-panel-item-bg px-6 hover:border-components-panel-bg-blur hover:bg-components-panel-on-panel-item-bg-hover',
        'data-dragging:border data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent',
      )}
    >
      {acceptedFile ? (
        <FileDropTrigger className="flex w-full items-center space-x-2 rounded-sm text-start focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden">
          <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
          <span className="flex w-0 grow">
            <span className="max-w-[calc(100%-30px)] truncate text-text-secondary">
              {acceptedFile.name.replace(/.csv$/, '')}
            </span>
            <span className="shrink-0 text-text-tertiary">.csv</span>
          </span>
          <span className="sr-only">{t(($) => $['generation.browse'], { ns: 'share' })}</span>
        </FileDropTrigger>
      ) : (
        <FileDropTrigger className="flex size-full items-center justify-center space-x-2 rounded-xl focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden">
          <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
          <span className="text-text-tertiary">
            {t(($) => $['generation.csvUploadTitle'], { ns: 'share' })}
            <span className="text-text-accent">
              {t(($) => $['generation.browse'], { ns: 'share' })}
            </span>
          </span>
        </FileDropTrigger>
      )}
    </FileDrop>
  )
}

export default React.memo(CSVReader)
