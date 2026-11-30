'use client'
import type { FC } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import { toast } from '@/app/notifications'

export type Props = Readonly<{
  file: File | undefined
  updateFile: (file?: File) => void
}>

const CSVUploader: FC<Props> = ({ file, updateFile }) => {
  const { t } = useTranslation(['appAnnotation', 'common', 'datasetCreation'])

  return (
    <FileDrop
      accept=".csv"
      className="group/file-drop mt-6"
      onFileSelect={(selected) => updateFile(selected)}
      onFilesReject={(rejections) => {
        toast.error(
          rejections.some(({ reason }) => reason === 'count')
            ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
            : t(($) => $['stepOne.uploader.validation.typeError'], { ns: 'datasetCreation' }),
        )
      }}
    >
      {!file && (
        <div className="flex h-20 items-center rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg system-sm-regular group-data-dragging/file-drop:border group-data-dragging/file-drop:border-components-dropzone-border-accent group-data-dragging/file-drop:bg-components-dropzone-bg-accent">
          <div className="flex w-full items-center justify-center space-x-2">
            <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
            <div className="text-text-tertiary">
              {t(($) => $['batchModal.csvUploadTitle'], { ns: 'appAnnotation' })}
              <FileDropTrigger className="inline rounded-sm border-none bg-transparent p-0 text-start text-text-accent focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden">
                {t(($) => $['batchModal.browse'], { ns: 'appAnnotation' })}
              </FileDropTrigger>
            </div>
          </div>
        </div>
      )}
      {file && (
        <div
          className={cn(
            'group flex h-20 items-center rounded-xl border border-components-panel-border bg-components-panel-bg px-6 text-sm font-normal',
            'hover:border-components-panel-bg-blur hover:bg-components-panel-bg-blur',
          )}
        >
          <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
          <div className="ms-2 flex w-0 grow">
            <span className="max-w-[calc(100%-30px)] overflow-hidden text-ellipsis whitespace-nowrap text-text-primary">
              {file.name.replace(/.csv$/, '')}
            </span>
            <span className="shrink-0 text-text-tertiary">.csv</span>
          </div>
          <div className="hidden items-center group-hover:flex">
            <FileDropTrigger render={<Button variant="secondary" />}>
              {t(($) => $['stepOne.uploader.change'], { ns: 'datasetCreation' })}
            </FileDropTrigger>
            <div className="mx-2 h-4 w-px bg-divider-regular" />
            <button
              type="button"
              className="border-none bg-transparent p-2 focus-visible:ring-1 focus-visible:ring-components-input-border-active focus-visible:outline-hidden"
              aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
              onClick={() => updateFile()}
            >
              <span aria-hidden="true" className="i-ri-delete-bin-line size-4 text-text-tertiary" />
            </button>
          </div>
        </div>
      )}
    </FileDrop>
  )
}

export default React.memo(CSVUploader)
