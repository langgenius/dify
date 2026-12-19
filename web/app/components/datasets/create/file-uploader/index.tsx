'use client'
import type { CustomFile as File, FileItem } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import FileListItem from './components/file-list-item'
import UploadDropzone from './components/upload-dropzone'
import { PROGRESS_ERROR } from './constants'
import { useFileItemsUpload } from './hooks/use-file-items-upload'
import { useFileUploadConfig } from './hooks/use-file-upload-config'

type IFileUploaderProps = {
  fileList: FileItem[]
  titleClassName?: string
  prepareFileList: (files: FileItem[]) => void
  onFileUpdate: (fileItem: FileItem, progress: number, list: FileItem[]) => void
  onFileListUpdate?: (files: FileItem[]) => void
  onPreview: (file: File) => void
  supportBatchUpload?: boolean
}

const FileUploader = ({
  fileList,
  titleClassName,
  prepareFileList,
  onFileUpdate,
  onFileListUpdate,
  onPreview,
  supportBatchUpload = false,
}: IFileUploaderProps) => {
  const { t } = useTranslation(['common', 'datasetCreation'])

  const { batch_count_limit } = useFileUploadConfig(supportBatchUpload)
  const { addFiles, removeFile } = useFileItemsUpload({
    source: 'datasets',
    fileList,
    batchCountLimit: batch_count_limit,
    prepareFileList,
    onFileUpdate,
    onFileListUpdate,
  })

  return (
    <div className="mb-5 w-full max-w-160">
      <h2 className={cn('mb-1 text-sm/6 font-semibold text-text-secondary', titleClassName)}>
        {t(($) => $['stepOne.uploader.title'], { ns: 'datasetCreation' })}
      </h2>

      <div role="status" aria-atomic="false" aria-relevant="additions text" className="sr-only">
        {fileList.map(({ fileID, file, progress }) => {
          // Transport progress can reach 100 before the server accepts the file.
          // Keep each announcement stable until its upload state changes.
          const message =
            progress === PROGRESS_ERROR
              ? t(($) => $['stepOne.uploader.failed'], { ns: 'datasetCreation' })
              : file.id
                ? t(($) => $['stepOne.uploader.completed'], { ns: 'datasetCreation' })
                : progress >= 0
                  ? t(($) => $.loading, { ns: 'common' })
                  : undefined
          return message ? <div key={fileID}>{`${file.name}: ${message}`}</div> : null
        })}
      </div>

      {(supportBatchUpload || fileList.length === 0) && (
        <UploadDropzone
          supportBatchUpload={supportBatchUpload}
          fileCount={fileList.length}
          className="mb-2 max-w-160"
          onFilesSelect={addFiles}
        />
      )}

      {fileList.length > 0 && (
        <div className="max-w-160 cursor-default space-y-1">
          {fileList.map((fileItem) => (
            <FileListItem
              key={fileItem.fileID}
              fileItem={fileItem}
              onPreview={onPreview}
              onRemove={removeFile}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export default FileUploader
