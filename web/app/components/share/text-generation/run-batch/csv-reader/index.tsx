'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useEffect, useId, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { readString } from 'react-papaparse'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'

type Props = Readonly<{
  onParsed: (data: string[][]) => void
}>

const CSVReader: FC<Props> = ({ onParsed }) => {
  const { t } = useTranslation(['share', 'common', 'datasetCreation'])
  const [acceptedFile, setAcceptedFile] = useState<File>()
  const errorId = useId()
  const [error, setError] = useState<string | null>(null)
  const activeReaderRef = useRef<FileReader | null>(null)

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

  useEffect(
    () => () => {
      activeReaderRef.current?.abort()
      activeReaderRef.current = null
    },
    [],
  )

  const handleFileSelect = (file: File) => {
    activeReaderRef.current?.abort()
    setError(null)
    setAcceptedFile(file)
    const reader = new FileReader()
    activeReaderRef.current = reader
    reader.addEventListener('load', () => {
      activeReaderRef.current = null
      readString<string[]>(typeof reader.result === 'string' ? reader.result : '', {
        complete: (results) => onParsed(results.data),
      })
    })
    reader.addEventListener('error', () => {
      activeReaderRef.current = null
      setAcceptedFile(undefined)
      setError(t(($) => $['fileUploader.uploadFromComputerReadError'], { ns: 'common' }))
    })
    reader.readAsText(file, 'utf-8')
  }

  return (
    <>
      <FileDrop
        accept=".csv,text/csv"
        onFileSelect={handleFileSelect}
        onFilesReject={(rejections) => {
          setError(
            rejections.some(({ reason }) => reason === 'count')
              ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
              : t(($) => $['fileUploader.fileExtensionNotSupport'], { ns: 'common' }),
          )
        }}
        className={cn(
          'flex h-20 items-center rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg system-sm-regular',
          acceptedFile &&
            'border-solid border-components-panel-border bg-components-panel-on-panel-item-bg hover:border-components-panel-bg-blur hover:bg-components-panel-on-panel-item-bg-hover',
          'data-dragging:border data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent',
        )}
      >
        {acceptedFile ? (
          <FileDropTrigger
            aria-describedby={error ? errorId : undefined}
            className="flex size-full items-center space-x-2 rounded-xl px-6 text-start focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
          >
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
          <FileDropTrigger
            aria-describedby={error ? errorId : undefined}
            className="flex size-full items-center justify-center space-x-2 rounded-xl focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
          >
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
      {error && (
        <p id={errorId} role="alert" className="mt-2 system-xs-regular text-text-destructive">
          {error}
        </p>
      )}
    </>
  )
}

export default React.memo(CSVReader)
