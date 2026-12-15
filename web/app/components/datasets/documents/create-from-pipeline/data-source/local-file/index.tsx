'use client'
import type { CustomFile as File, FileItem } from '@/models/datasets'
import { produce } from 'immer'
import UploadDropzone from '@/app/components/datasets/create/file-uploader/components/upload-dropzone'
import { useFileItemsUpload } from '@/app/components/datasets/create/file-uploader/hooks/use-file-items-upload'
import { useFileUploadConfig } from '@/app/components/datasets/create/file-uploader/hooks/use-file-upload-config'
import { useDataSourceStore, useDataSourceStoreWithSelector } from '../store'
import FileListItem from './components/file-list-item'

type LocalFileProps = {
  allowedExtensions: string[]
  supportBatchUpload?: boolean
}

const LocalFile = ({ allowedExtensions, supportBatchUpload = true }: LocalFileProps) => {
  const localFileList = useDataSourceStoreWithSelector((state) => state.localFileList)
  const dataSourceStore = useDataSourceStore()
  const { batch_count_limit } = useFileUploadConfig(supportBatchUpload)
  const setLocalFileList = (files: FileItem[]) => dataSourceStore.getState().setLocalFileList(files)
  const { addFiles, removeFile } = useFileItemsUpload({
    source: 'knowledge_pipeline',
    fileList: localFileList,
    batchCountLimit: batch_count_limit,
    prepareFileList: setLocalFileList,
    onFileUpdate: (fileItem, progress, list) =>
      setLocalFileList(
        produce(list, (draft) => {
          const targetIndex = draft.findIndex((file) => file.fileID === fileItem.fileID)
          if (targetIndex !== -1)
            draft[targetIndex] = { ...draft[targetIndex], ...fileItem, progress }
        }),
      ),
    onFileListUpdate: setLocalFileList,
  })
  const handlePreview = (file: File) => {
    if (file?.id) dataSourceStore.getState().setCurrentLocalFile(file)
  }

  return (
    <div className="flex flex-col">
      {(supportBatchUpload || localFileList.length === 0) && (
        <UploadDropzone
          supportBatchUpload={supportBatchUpload}
          allowedExtensions={allowedExtensions}
          fileCount={localFileList.length}
          onFilesSelect={addFiles}
        />
      )}
      {localFileList.length > 0 && (
        <div className="mt-1 flex flex-col gap-y-1">
          {localFileList.map((fileItem) => (
            <FileListItem
              key={fileItem.fileID}
              fileItem={fileItem}
              onPreview={handlePreview}
              onRemove={removeFile}
            />
          ))}
        </div>
      )}
    </div>
  )
}

export default LocalFile
