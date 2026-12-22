import type { PostFilesUploadData } from '@dify/contracts/api/console/files/types.gen'
import type { CustomFile as File, FileItem } from '@/models/datasets'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { consoleClient } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { PROGRESS_COMPLETE, PROGRESS_ERROR, PROGRESS_NOT_STARTED } from '../constants'

type UseFileItemsUploadOptions = {
  source: NonNullable<PostFilesUploadData['body']['source']>
  fileList: FileItem[]
  batchCountLimit: number
  prepareFileList: (files: FileItem[]) => void
  onFileUpdate: (fileItem: FileItem, progress: number, list: FileItem[]) => void
  onFileListUpdate?: (files: FileItem[]) => void
}

export const useFileItemsUpload = ({
  source,
  fileList,
  batchCountLimit,
  prepareFileList,
  onFileUpdate,
  onFileListUpdate,
}: UseFileItemsUploadOptions) => {
  const { t } = useTranslation(['datasetCreation'])
  const describeRequestError = useRequestErrorDescriber()
  const fileListRef = useRef<FileItem[]>(fileList)

  const uploadFileItem = (fileItem: FileItem): Promise<FileItem> =>
    consoleClient.files.upload
      .post(
        { body: { file: fileItem.file, source } },
        {
          context: {
            onUploadProgress: ({ loaded, total }) => {
              const percent = Math.floor((loaded / total) * 100)
              onFileUpdate(fileItem, percent, fileListRef.current)
            },
          },
        },
      )
      .then((res) => {
        const completeFile = {
          fileID: fileItem.fileID,
          file: res as unknown as File,
          progress: PROGRESS_NOT_STARTED,
        }
        const index = fileListRef.current.findIndex((item) => item.fileID === fileItem.fileID)
        fileListRef.current[index] = completeFile
        onFileUpdate(completeFile, PROGRESS_COMPLETE, fileListRef.current)
        return { ...completeFile }
      })
      .catch((e) => {
        toast.error(
          describeRequestError(
            e,
            t(($) => $['stepOne.uploader.failed'], { ns: 'datasetCreation' }),
          ),
        )
        onFileUpdate(fileItem, PROGRESS_ERROR, fileListRef.current)
        return { ...fileItem }
      })

  const uploadInBatches = async (fileItems: FileItem[]) => {
    for (let start = 0; start < fileItems.length; start += batchCountLimit) {
      const batch = fileItems.slice(start, start + batchCountLimit)
      batch.forEach((item) => (item.progress = 0))
      await Promise.all(batch.map(uploadFileItem))
    }
  }

  const addFiles = (files: File[]) => {
    const preparedFiles = files.map((file, index) => ({
      fileID: `file${index}-${Date.now()}`,
      file,
      progress: PROGRESS_NOT_STARTED,
    }))
    const newFiles = [...fileListRef.current, ...preparedFiles]
    prepareFileList(newFiles)
    fileListRef.current = newFiles
    void uploadInBatches(preparedFiles)
  }

  const removeFile = (fileID: string) => {
    fileListRef.current = fileListRef.current.filter((item) => item.fileID !== fileID)
    onFileListUpdate?.([...fileListRef.current])
  }

  return { addFiles, removeFile }
}
