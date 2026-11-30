'use client'

import type { KnowledgeFsUploadPhase } from '../upload/knowledge-fs-upload'
import type { DocumentUploadIssue } from '../upload/policy'
import type { FileScanFailure } from '@/features/file-scan/scan-failure'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import { FileDrop, FileDropTrigger } from '@/app/components/base/file-drop'
import { createRequestId } from '../request-id'
import { DocumentUploadFileList } from '../upload/file-list'
import { DocumentUploadPlanNotice } from '../upload/plan-notice'
import {
  DOCUMENT_UPLOAD_ACCEPT,
  documentUploadIssue,
  uniqueDocumentUploadFiles,
} from '../upload/policy'

export type QueuedUpload = {
  file: File
  id: string
  issue?: DocumentUploadIssue
  stagedUploadId?: string
  stagingFailed?: boolean
}

function createQueuedUpload(file: File, fileSizeLimitMb: number): QueuedUpload {
  return {
    file,
    id: createRequestId(),
    issue: documentUploadIssue(file, fileSizeLimitMb),
  }
}

function mergeFiles(current: QueuedUpload[], files: File[], fileSizeLimitMb: number) {
  return [
    ...current,
    ...uniqueDocumentUploadFiles(
      current.map(({ file }) => file),
      files,
    ).map((file) => createQueuedUpload(file, fileSizeLimitMb)),
  ]
}

function revealDropzone(element: HTMLButtonElement | null) {
  element?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}

export function CreateUploadQueue({
  disabled,
  fileSizeLimitMb,
  supportBatchUpload,
  uploadFailures,
  uploadPhases = new Map(),
  uploading,
  uploads,
  onChange,
}: {
  disabled: boolean
  fileSizeLimitMb: number
  supportBatchUpload: boolean
  uploadFailures?: ReadonlyMap<File, FileScanFailure>
  uploadPhases?: ReadonlyMap<File, KnowledgeFsUploadPhase>
  uploading: boolean
  uploads: QueuedUpload[]
  onChange: (uploads: QueuedUpload[]) => void
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeCreate'])
  const validUploadCount = uploads.filter(({ issue }) => !issue).length

  const addFiles = (files: File[]) => onChange(mergeFiles(uploads, files, fileSizeLimitMb))

  const trigger = (
    <FileDropTrigger
      ref={revealDropzone}
      aria-label={t(($) => $.uploadFiles)}
      className={cn(
        'flex min-h-16 w-full scroll-mb-4 flex-col items-center justify-center gap-1 rounded-[10px] border border-dashed border-divider-regular bg-background-section px-4 py-2 text-center outline-hidden transition-colors focus-visible:ring-2 focus-visible:ring-state-accent-solid motion-reduce:transition-none',
        'disabled:cursor-not-allowed disabled:opacity-60',
        'hover:not-disabled:border-components-option-card-option-selected-border hover:not-disabled:bg-state-base-hover',
        'group-data-dragging:border-components-option-card-option-selected-border group-data-dragging:bg-state-base-hover',
      )}
    >
      <span className="flex items-center gap-1.5 system-xs-medium text-text-primary">
        <span
          aria-hidden
          className={cn(
            'size-5 text-text-tertiary',
            uploading
              ? 'i-ri-loader-2-line animate-spin motion-reduce:animate-none'
              : 'i-ri-upload-cloud-2-line',
          )}
        />
        {uploading
          ? t(($) => $.uploadingFiles, { ns: 'knowledgeCreate' })
          : t(($) => $.uploadDropZoneTitle, { ns: 'knowledgeCreate' })}
      </span>
      <span className="system-2xs-medium text-text-tertiary">
        {t(($) => $.documentUploadFormats, { size: fileSizeLimitMb })}
      </span>
    </FileDropTrigger>
  )

  return (
    <div className="mx-[14.5px] mt-[-3.5px] mb-[14.5px] space-y-3">
      <FileDrop
        multiple={supportBatchUpload}
        accept={DOCUMENT_UPLOAD_ACCEPT}
        disabled={disabled}
        className="group"
        onFilesSelect={(_, { files }) => addFiles(files)}
        onFilesReject={(rejections, { files }) => {
          if (rejections.length === files.length) addFiles(files)
        }}
      >
        {trigger}
      </FileDrop>

      <DocumentUploadPlanNotice fileSizeLimitMb={fileSizeLimitMb} />

      {!!uploads.length && (
        <section aria-label={t(($) => $.uploadFiles)}>
          <h3 className="system-sm-semibold text-text-primary">
            {t(($) => $.selectedFiles, {
              ns: 'knowledgeCreate',
              total: uploads.length,
              valid: validUploadCount,
            })}
          </h3>
          <DocumentUploadFileList
            ariaLabel={t(($) => $.uploadFiles)}
            className="mt-2"
            disabled={disabled}
            fileSizeLimitMb={fileSizeLimitMb}
            items={uploads}
            uploadFailures={uploadFailures}
            uploadProgress={uploadPhases}
            variant="compact"
            onRemove={(upload) =>
              onChange(uploads.filter((candidate) => candidate.id !== upload.id))
            }
          />
        </section>
      )}
    </div>
  )
}
