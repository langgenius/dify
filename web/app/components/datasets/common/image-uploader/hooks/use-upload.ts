import type { FileEntity, FileUploadConfig } from '../types'
import { useQuery } from '@tanstack/react-query'
import { produce } from 'immer'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { fileUpload } from '@/app/components/base/file-uploader/file-upload'
import { toast } from '@/app/notifications'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { ACCEPT_TYPES } from '../constants'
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

  const checkFileSize = (file: File) => {
    const { size } = file
    return size <= fileUploadConfig.imageFileSizeLimit * 1024 * 1024
  }

  const showErrorMessage = (type: 'type' | 'size') => {
    if (type === 'type')
      toast.error(t(($) => $['fileUploader.fileExtensionNotSupport'], { ns: 'common' }))
    else
      toast.error(
        t(($) => $['imageUploader.fileSizeLimitExceeded'], {
          ns: 'dataset',
          size: fileUploadConfig.imageFileSizeLimit,
        }),
      )
  }

  const getValidFiles = (files: File[]) => {
    let validType = true
    let validSize = true
    const validFiles = files.filter((file) => {
      if (!ACCEPT_TYPES.includes(getFileType(file).toLowerCase())) {
        validType = false
        return false
      }
      if (!checkFileSize(file)) {
        validSize = false
        return false
      }
      return true
    })
    if (!validType) showErrorMessage('type')
    else if (!validSize) showErrorMessage('size')
    return validFiles
  }

  const handleAddFile = (newFile: FileEntity) => {
    const { files, setFiles } = fileStore.getState()

    const newFiles = produce(files, (draft) => {
      draft.push(newFile)
    })
    setFiles(newFiles)
  }

  const handleUpdateFile = (newFile: FileEntity) => {
    const { files, setFiles } = fileStore.getState()

    const newFiles = produce(files, (draft) => {
      const index = draft.findIndex((file) => file.id === newFile.id)

      if (index > -1) draft[index] = newFile
    })
    setFiles(newFiles)
  }

  const handleRemoveFile = (fileId: string) => {
    const { files, setFiles } = fileStore.getState()

    const newFiles = files.filter((file) => file.id !== fileId)
    setFiles(newFiles)
  }

  const handleReUploadFile = (fileId: string) => {
    const { files, setFiles } = fileStore.getState()
    const index = files.findIndex((file) => file.id === fileId)

    if (index > -1) {
      const uploadingFile = files[index]!
      const newFiles = produce(files, (draft) => {
        draft[index]!.progress = 0
      })
      setFiles(newFiles)
      fileUpload({
        file: uploadingFile.originalFile!,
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
  }

  const handleLocalFileUpload = (file: File) => {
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
  }

  const handleFileUpload = (newFiles: File[]) => {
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
  }

  const handleFilesSelect = (files: File[]) => {
    handleFileUpload(getValidFiles(files.slice(0, fileUploadConfig.imageFileBatchLimit)))
  }

  return {
    fileUploadConfig,
    handleFilesSelect,
    handleRemoveFile,
    handleReUploadFile,
  }
}
