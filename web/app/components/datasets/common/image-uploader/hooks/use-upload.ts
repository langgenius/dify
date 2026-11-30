import type { FileEntity, FileUploadConfig } from '../types'
import type { FileDropRejection } from '@/app/components/base/file-drop'
import { useQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { fileUpload } from '@/app/components/base/file-uploader/utils'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { useFileStore } from '../store'
import { getFileType, getFileUploadConfig } from '../utils'

export const useImageUploadConfig = (): FileUploadConfig => {
  const { data } = useQuery(consoleQuery.files.upload.get.queryOptions())
  return useMemo(() => getFileUploadConfig(data), [data])
}

export const useUpload = () => {
  const { t } = useTranslation(['common', 'dataset', 'datasetHitTesting'])
  const describeRequestError = useRequestErrorDescriber()
  const fileStore = useFileStore()

  const fileUploadConfig = useImageUploadConfig()

  const checkFileSize = useCallback(
    (file: File) => {
      const { size } = file
      return size <= fileUploadConfig.imageFileSizeLimit * 1024 * 1024
    },
    [fileUploadConfig],
  )

  const showErrorMessage = useCallback(
    (type: 'type' | 'size') => {
      if (type === 'type')
        toast.error(t(($) => $['fileUploader.fileExtensionNotSupport'], { ns: 'common' }))
      else
        toast.error(
          t(($) => $['imageUploader.fileSizeLimitExceeded'], {
            ns: 'dataset',
            size: fileUploadConfig.imageFileSizeLimit,
          }),
        )
    },
    [fileUploadConfig, t],
  )

  const getValidFiles = useCallback(
    (files: File[]) => {
      const validFiles = files.filter(checkFileSize)
      if (validFiles.length < files.length) showErrorMessage('size')
      return validFiles
    },
    [checkFileSize, showErrorMessage],
  )

  const handleAddFile = useCallback(
    (newFile: FileEntity) => {
      const { files, setFiles } = fileStore.getState()

      const newFiles = produce(files, (draft) => {
        draft.push(newFile)
      })
      setFiles(newFiles)
    },
    [fileStore],
  )

  const handleUpdateFile = useCallback(
    (newFile: FileEntity) => {
      const { files, setFiles } = fileStore.getState()

      const newFiles = produce(files, (draft) => {
        const index = draft.findIndex((file) => file.id === newFile.id)

        if (index > -1) draft[index] = newFile
      })
      setFiles(newFiles)
    },
    [fileStore],
  )

  const handleRemoveFile = useCallback(
    (fileId: string) => {
      const { files, setFiles } = fileStore.getState()

      const newFiles = files.filter((file) => file.id !== fileId)
      setFiles(newFiles)
    },
    [fileStore],
  )

  const handleReUploadFile = useCallback(
    (fileId: string) => {
      const { files, setFiles } = fileStore.getState()
      const index = files.findIndex((file) => file.id === fileId)

      if (index > -1) {
        const uploadingFile = files[index]!
        const newFiles = produce(files, (draft) => {
          draft[index]!.progress = 0
        })
        setFiles(newFiles)
        fileUpload({
          file: uploadingFile!.originalFile!,
          onProgressCallback: (progress) => {
            handleUpdateFile({ ...uploadingFile, progress })
          },
          onSuccessCallback: (res) => {
            handleUpdateFile({ ...uploadingFile, uploadedId: res.id, progress: 100 })
          },
          onErrorCallback: (error) => {
            const errorMessage = describeRequestError(
              error,
              t(($) => $['fileUploader.uploadFromComputerUploadError'], { ns: 'common' }),
            )
            toast.error(errorMessage)
            handleUpdateFile({ ...uploadingFile, progress: -1 })
          },
        })
      }
    },
    [fileStore, t, handleUpdateFile, describeRequestError],
  )

  const handleLocalFileUpload = useCallback(
    (file: File) => {
      const reader = new FileReader()
      const isImage = file.type.startsWith('image')

      reader.addEventListener(
        'load',
        () => {
          const uploadingFile = {
            id: uuid4(),
            name: file.name,
            extension: getFileType(file),
            mimeType: file.type,
            size: file.size,
            progress: 0,
            originalFile: file,
            base64Url: isImage ? (reader.result as string) : '',
          }
          handleAddFile(uploadingFile)
          fileUpload({
            file: uploadingFile.originalFile,
            onProgressCallback: (progress) => {
              handleUpdateFile({ ...uploadingFile, progress })
            },
            onSuccessCallback: (res) => {
              handleUpdateFile({
                ...uploadingFile,
                extension: res.extension,
                mimeType: res.mime_type,
                size: res.size,
                uploadedId: res.id,
                progress: 100,
              })
            },
            onErrorCallback: (error) => {
              const errorMessage = describeRequestError(
                error,
                t(($) => $['fileUploader.uploadFromComputerUploadError'], { ns: 'common' }),
              )
              toast.error(errorMessage)
              handleUpdateFile({ ...uploadingFile, progress: -1 })
            },
          })
        },
        false,
      )
      reader.addEventListener(
        'error',
        () => {
          toast.error(t(($) => $['fileUploader.uploadFromComputerReadError'], { ns: 'common' }))
        },
        false,
      )
      reader.readAsDataURL(file)
    },
    [t, handleAddFile, handleUpdateFile, describeRequestError],
  )

  const handleFileUpload = useCallback(
    (newFiles: File[]) => {
      const { files } = fileStore.getState()
      const { singleChunkAttachmentLimit } = fileUploadConfig
      if (newFiles.length === 0) return
      if (files.length + newFiles.length > singleChunkAttachmentLimit) {
        toast.error(
          t(($) => $['imageUploader.singleChunkAttachmentLimitTooltip'], {
            ns: 'datasetHitTesting',
            limit: singleChunkAttachmentLimit,
          }),
        )
        return
      }
      for (const file of newFiles) handleLocalFileUpload(file)
    },
    [fileUploadConfig, fileStore, t, handleLocalFileUpload],
  )

  const handleFilesSelect = useCallback(
    (files: File[]) => {
      handleFileUpload(getValidFiles(files))
    },
    [getValidFiles, handleFileUpload],
  )

  const handleFilesReject = useCallback(
    (rejections: FileDropRejection[]) => {
      if (rejections.some(({ reason }) => reason === 'type')) showErrorMessage('type')
    },
    [showErrorMessage],
  )

  return {
    fileUploadConfig,
    handleFilesSelect,
    handleFilesReject,
    handleRemoveFile,
    handleReUploadFile,
  }
}
