'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { readString } from 'react-papaparse'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'

type Props = Readonly<{
  onParsed: (data: string[][]) => void
}>

const CSVReader: FC<Props> = ({ onParsed }) => {
  const { t } = useTranslation(['share'])
  const [acceptedFile, setAcceptedFile] = useState<File>()

  const handleFileSelect = async (file: File) => {
    setAcceptedFile(file)
    readString<string[]>(await file.text(), {
      complete: (results) => onParsed(results.data),
    })
  }

  return (
    <FileDrop
      accept="text/csv, .csv, application/vnd.ms-excel"
      onFileSelect={(file) => void handleFileSelect(file)}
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
        </FileDropTrigger>
      ) : (
        <div className="flex w-full items-center justify-center space-x-2">
          <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
          <div className="text-text-tertiary">
            {t(($) => $['generation.csvUploadTitle'], { ns: 'share' })}
            <FileDropTrigger className="rounded-sm text-text-accent focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden">
              {t(($) => $['generation.browse'], { ns: 'share' })}
            </FileDropTrigger>
          </div>
        </div>
      )}
    </FileDrop>
  )
}

export default React.memo(CSVReader)
