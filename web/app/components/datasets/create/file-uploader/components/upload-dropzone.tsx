'use client'
import type { FileDropRejection } from '@/app/components/base/file-drop'
import type { CustomFile as File } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import { toast } from '@/app/notifications'
import { deploymentEditionAtom } from '@/features/system-features/state'
import { LanguagesSupported } from '@/i18n/language'
import { consoleQuery } from '@/service/console'
import { getFileExtension } from '@/utils/format'
import { useFileUploadConfig } from '../hooks/use-file-upload-config'

type UploadDropzoneProps = {
  supportBatchUpload: boolean
  /** Overrides the supported extensions from the API, including an empty list. */
  allowedExtensions?: string[]
  fileCount: number
  className?: string
  onFilesSelect: (files: File[]) => void
}

const UploadDropzone = ({
  supportBatchUpload,
  allowedExtensions,
  fileCount,
  className,
  onFilesSelect,
}: UploadDropzoneProps) => {
  const { t } = useTranslation(['datasetCreation'])
  const locale = useLocale()
  const isCloudEdition = useAtomValue(deploymentEditionAtom) === 'CLOUD'
  const fileUploadConfig = useFileUploadConfig(supportBatchUpload)
  const { data: supportFileTypesResponse } = useQuery({
    ...consoleQuery.files.supportType.get.queryOptions(),
    enabled: allowedExtensions === undefined,
  })
  const supportTypes = allowedExtensions ?? supportFileTypesResponse?.allowed_extensions ?? []
  const acceptTypes = supportTypes.map((ext) => `.${ext.toLowerCase()}`)
  const supportTypesShowNames = supportTypes
    .map((item) => {
      const displayNames: Record<string, string> = {
        md: 'markdown',
        pptx: 'pptx',
        htm: 'html',
        xlsx: 'xlsx',
        docx: 'docx',
      }
      return (displayNames[item] || item).toLowerCase()
    })
    .filter((item, index, self) => self.indexOf(item) === index)
    .map((item) => item.toUpperCase())
    .join(locale !== LanguagesSupported[1] ? ', ' : '、 ')

  const isValid = (file: File) => {
    const isValidType = acceptTypes.includes(`.${getFileExtension(file.name)}`.toLowerCase())
    if (!isValidType)
      toast.error(t(($) => $['stepOne.uploader.validation.typeError'], { ns: 'datasetCreation' }))
    const isValidSize = file.size <= fileUploadConfig.file_size_limit * 1024 * 1024
    if (!isValidSize)
      toast.error(
        t(($) => $['stepOne.uploader.validation.size'], {
          ns: 'datasetCreation',
          size: fileUploadConfig.file_size_limit,
        }),
      )
    return isValidType && isValidSize
  }

  const selectFiles = (files: File[]) => {
    const validFiles = files.filter(isValid)
    if (!validFiles.length) return
    if (isCloudEdition && validFiles.length + fileCount > fileUploadConfig.file_upload_limit) {
      toast.error(
        t(($) => $['stepOne.uploader.validation.filesNumber'], {
          ns: 'datasetCreation',
          filesNumber: fileUploadConfig.file_upload_limit,
        }),
      )
      return
    }
    onFilesSelect(validFiles)
  }

  const rejectFiles = (rejections: FileDropRejection[]) => {
    if (rejections.some(({ reason }) => reason === 'type'))
      toast.error(t(($) => $['stepOne.uploader.validation.typeError'], { ns: 'datasetCreation' }))
    if (!supportBatchUpload && rejections.some(({ reason }) => reason === 'count'))
      toast.error(t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' }))
  }

  return (
    <FileDrop
      accept={acceptTypes.join(',')}
      multiple={supportBatchUpload}
      maxFiles={fileUploadConfig.batch_count_limit}
      expandDirectories
      onFilesSelect={selectFiles}
      onFilesReject={rejectFiles}
      className={cn(
        'box-border flex min-h-20 flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-4 py-3 text-xs/4 text-text-tertiary data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent',
        className,
      )}
    >
      <div className="flex min-h-5 items-center justify-center text-sm/4 text-text-secondary">
        <span className="me-2 i-ri-upload-cloud-2-line size-5" />
        <span>
          {supportBatchUpload
            ? t(($) => $['stepOne.uploader.button'], { ns: 'datasetCreation' })
            : t(($) => $['stepOne.uploader.buttonSingleFile'], { ns: 'datasetCreation' })}
          {acceptTypes.length > 0 && (
            <FileDropTrigger className="font-inherit ms-1 inline appearance-none rounded-sm border-0 bg-transparent p-0 text-text-accent focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden">
              {t(($) => $['stepOne.uploader.browse'], { ns: 'datasetCreation' })}
            </FileDropTrigger>
          )}
        </span>
      </div>
      <div>
        {isCloudEdition
          ? t(($) => $['stepOne.uploader.tipWithTotalLimit'], {
              ns: 'datasetCreation',
              size: fileUploadConfig.file_size_limit,
              supportTypes: supportTypesShowNames,
              batchCount: fileUploadConfig.batch_count_limit,
              totalCount: fileUploadConfig.file_upload_limit,
            })
          : t(($) => $['stepOne.uploader.tip'], {
              ns: 'datasetCreation',
              size: fileUploadConfig.file_size_limit,
              supportTypes: supportTypesShowNames,
              batchCount: fileUploadConfig.batch_count_limit,
            })}
      </div>
    </FileDrop>
  )
}

export default UploadDropzone
