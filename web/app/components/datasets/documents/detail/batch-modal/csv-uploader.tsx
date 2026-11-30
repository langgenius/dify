'use client'
import type { FC } from 'react'
import type { FileItem } from '@/models/datasets'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import * as React from 'react'
import { useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import SimplePieChart from '@/app/components/base/simple-pie-chart'
import { toast } from '@/app/notifications'
import { useResolvedTheme } from '@/features/theme/hooks'
import { consoleClient, consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'

type Props = Readonly<{
  file: FileItem | undefined
  updateFile: (file?: FileItem) => void
}>
const CSVUploader: FC<Props> = ({ file, updateFile }) => {
  const { t } = useTranslation(['common', 'datasetCreation', 'datasetDocuments'])
  const describeRequestError = useRequestErrorDescriber()
  const { data: fileUploadConfigResponse } = useQuery(consoleQuery.files.upload.get.queryOptions())
  const fileUploadConfig = useMemo(
    () => ({
      ...fileUploadConfigResponse,
      file_size_limit:
        fileUploadConfigResponse?.knowledge_file_size_limit ??
        fileUploadConfigResponse?.file_size_limit ??
        15,
    }),
    [fileUploadConfigResponse],
  )
  const fileUpload = useCallback(
    async (fileItem: FileItem): Promise<FileItem> => {
      fileItem.progress = 0
      return consoleClient.files.upload
        .post(
          { body: { file: fileItem.file, source: 'datasets' } },
          {
            context: {
              onUploadProgress: ({ loaded, total }) => {
                const progress = Math.floor((loaded / total) * 100)
                updateFile({
                  ...fileItem,
                  progress,
                })
              },
            },
          },
        )
        .then((res) => {
          const updatedFile = Object.assign({}, fileItem.file, {
            id: res.id,
            ...(res as Partial<File>),
          }) as File
          const completeFile: FileItem = {
            fileID: fileItem.fileID,
            file: updatedFile,
            progress: 100,
          }
          updateFile(completeFile)
          return Promise.resolve({ ...completeFile })
        })
        .catch((e) => {
          const errorMessage = describeRequestError(
            e,
            t(($) => $['stepOne.uploader.failed'], { ns: 'datasetCreation' }),
          )
          toast.error(errorMessage)
          const errorFile = {
            ...fileItem,
            progress: -2,
          }
          updateFile(errorFile)
          return Promise.resolve({ ...errorFile })
        })
        .finally()
    },
    [t, updateFile, describeRequestError],
  )
  const uploadFile = useCallback(
    async (fileItem: FileItem) => {
      await fileUpload(fileItem)
    },
    [fileUpload],
  )
  const initialUpload = useCallback(
    (file?: File) => {
      if (!file) return false
      const newFile: FileItem = {
        fileID: `file0-${Date.now()}`,
        file,
        progress: -1,
      }
      updateFile(newFile)
      uploadFile(newFile)
    },
    [updateFile, uploadFile],
  )
  const isValid = useCallback(
    (file: File) => {
      const isValidSize = file.size <= fileUploadConfig.file_size_limit * 1024 * 1024
      if (!isValidSize)
        toast.error(
          t(($) => $['stepOne.uploader.validation.size'], {
            ns: 'datasetCreation',
            size: fileUploadConfig.file_size_limit,
          }),
        )
      return isValidSize
    },
    [fileUploadConfig, t],
  )
  const selectFile = (currentFile: File) => {
    if (!isValid(currentFile)) return
    initialUpload(currentFile)
  }
  const rejectFiles = (rejections: { reason: 'type' | 'count' }[]) => {
    if (rejections.some(({ reason }) => reason === 'count'))
      toast.error(t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' }))
    else
      toast.error(t(($) => $['stepOne.uploader.validation.typeError'], { ns: 'datasetCreation' }))
  }
  const theme = useResolvedTheme()
  const chartColor = useMemo(() => (theme === 'dark' ? '#5289ff' : '#296dff'), [theme])
  return (
    <div className="mt-6">
      <FileDrop
        accept=".csv"
        onFileSelect={selectFile}
        onFilesReject={rejectFiles}
        className="group/csv-drop"
      >
        {!file && (
          <div className="flex h-20 items-center rounded-xl border border-dashed border-components-panel-border bg-components-panel-bg-blur text-sm font-normal group-data-dragging/csv-drop:border-divider-subtle group-data-dragging/csv-drop:bg-components-panel-on-panel-item-bg-hover">
            <div className="flex w-full items-center justify-center space-x-2">
              <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
              <div className="text-text-secondary">
                {t(($) => $['list.batchModal.csvUploadTitle'], { ns: 'datasetDocuments' })}
                <FileDropTrigger className="inline rounded-sm border-none bg-transparent p-0 text-start text-text-accent focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden">
                  {t(($) => $['list.batchModal.browse'], { ns: 'datasetDocuments' })}
                </FileDropTrigger>
              </div>
            </div>
          </div>
        )}
        {file && (
          <div
            className={cn(
              'group flex h-20 items-center rounded-xl border border-components-panel-border bg-components-panel-bg-blur px-6 text-sm font-normal',
              'hover:border-divider-subtle hover:bg-components-panel-on-panel-item-bg-hover',
            )}
          >
            <span aria-hidden className="i-custom-public-files-csv h-8.5 w-8 shrink-0" />
            <div className="ms-2 flex w-0 grow">
              <span className="max-w-[calc(100%-30px)] overflow-hidden text-ellipsis whitespace-nowrap text-text-primary">
                {file.file.name.replace(/.csv$/, '')}
              </span>
              <span className="shrink-0 text-text-secondary">.csv</span>
            </div>
            <div className="hidden items-center group-hover:flex">
              {file.progress < 100 && file.progress >= 0 && (
                <>
                  <SimplePieChart
                    percentage={file.progress}
                    stroke={chartColor}
                    fill={chartColor}
                    animationDuration={0}
                  />
                  <div className="mx-2 h-4 w-px bg-text-secondary" />
                </>
              )}
              <FileDropTrigger render={<Button />}>
                {t(($) => $['stepOne.uploader.change'], { ns: 'datasetCreation' })}
              </FileDropTrigger>
              <div className="mx-2 h-4 w-px bg-text-secondary" />
              <button
                type="button"
                className="border-none bg-transparent p-2 focus-visible:ring-1 focus-visible:ring-components-input-border-active focus-visible:outline-hidden"
                aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
                onClick={() => updateFile()}
              >
                <span
                  aria-hidden="true"
                  className="i-ri-delete-bin-line size-4 text-text-secondary"
                />
              </button>
            </div>
          </div>
        )}
      </FileDrop>
    </div>
  )
}
export default React.memo(CSVUploader)
