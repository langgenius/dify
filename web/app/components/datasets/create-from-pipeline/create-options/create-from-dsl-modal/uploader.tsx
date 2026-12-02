'use client'
import type { FC } from 'react'
import type { FileDropRejection } from '@/app/components/base/file-drop'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import * as React from 'react'
import { useId, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import { formatFileSize } from '@/utils/format'

type Props = Readonly<{
  file: File | undefined
  updateFile: (file?: File) => void
  className?: string
}>
const Uploader: FC<Props> = ({ file, updateFile, className }) => {
  const { t } = useTranslation(['app', 'common', 'datasetCreation'])
  const errorId = useId()
  const [error, setError] = useState<string | null>(null)
  const selectFile = (selected: File) => {
    setError(null)
    updateFile(selected)
  }
  const rejectFiles = (rejections: FileDropRejection[]) => {
    if (rejections.some(({ reason }) => reason === 'count'))
      setError(t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' }))
    else setError(t(($) => $['stepOne.uploader.validation.typeError'], { ns: 'datasetCreation' }))
  }
  return (
    <div className={cn('mt-6', className)}>
      <FileDrop
        accept=".pipeline"
        onFileSelect={selectFile}
        onFilesReject={rejectFiles}
        className="group/dsl-drop"
      >
        {!file && (
          <div className="flex h-12 items-center rounded-[10px] border border-dashed border-components-dropzone-border bg-components-dropzone-bg text-sm font-normal group-data-dragging/dsl-drop:border-components-dropzone-border-accent group-data-dragging/dsl-drop:bg-components-dropzone-bg-accent">
            <div className="flex w-full items-center justify-center space-x-2">
              <span
                aria-hidden="true"
                className="i-ri-upload-cloud-2-line size-6 text-text-tertiary"
              />
              <div className="text-text-tertiary">
                {t(($) => $['dslUploader.button'], { ns: 'app' })}
                <FileDropTrigger
                  aria-describedby={error ? errorId : undefined}
                  className="inline rounded-sm border-none bg-transparent p-0 ps-1 text-start text-text-accent focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
                >
                  {t(($) => $['dslUploader.browse'], { ns: 'app' })}
                </FileDropTrigger>
              </div>
            </div>
          </div>
        )}
        {file && (
          <div className="group flex items-center rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs hover:bg-components-panel-on-panel-item-bg-hover">
            <div className="flex items-center justify-center p-3">
              <span
                aria-hidden="true"
                className="i-ri-node-tree size-6 shrink-0 text-text-secondary"
              />
            </div>
            <div className="flex grow flex-col items-start gap-0.5 py-1 pe-2">
              <span className="font-inter max-w-[calc(100%-30px)] overflow-hidden text-[12px] leading-4 font-medium text-ellipsis whitespace-nowrap text-text-secondary">
                {file.name}
              </span>
              <div className="font-inter flex h-3 items-center gap-1 self-stretch text-2xs leading-3 font-medium text-text-tertiary uppercase">
                <span>PIPELINE</span>
                <span className="text-text-quaternary">·</span>
                <span>{formatFileSize(file.size)}</span>
              </div>
            </div>
            <div className="flex items-center pe-3 not-group-hover:not-group-focus-within:sr-only">
              <IconButton
                aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
                onClick={() => updateFile()}
              >
                <span
                  aria-hidden="true"
                  className="i-ri-delete-bin-line size-4 text-text-tertiary"
                />
              </IconButton>
            </div>
          </div>
        )}
      </FileDrop>
      {error && (
        <p id={errorId} role="alert" className="mt-2 system-xs-regular text-text-destructive">
          {error}
        </p>
      )}
    </div>
  )
}
export default React.memo(Uploader)
