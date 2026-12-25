import type { MessageFile } from '@dify/contracts/api/web/types.gen'
import type { FileEntity } from '@/app/components/base/file-uploader/types'
import type { FileResponse } from '@/types/workflow'
import { getProcessedFilesFromResponse } from '@/app/components/base/file-uploader/utils'
import { TransferMethod } from '@/types/app'

export type MessageFileInput = Partial<Omit<MessageFile, 'transfer_method'>> & {
  related_id?: string | null
  extension?: string | null
  transfer_method?: string | null
  remote_url?: string | null
}

type PartitionedMessageFiles = {
  allFiles: FileEntity[]
  questionFiles: FileEntity[]
  answerFiles: FileEntity[]
}

/** Preserve the message-file ID used by thought references while adapting API fields for display. */
const toFileResponse = (file: MessageFileInput): FileResponse => ({
  related_id: file.related_id || file.id || '',
  extension: file.extension || '',
  filename: file.filename || '',
  size: file.size ?? 0,
  mime_type: file.mime_type || file.type || '',
  transfer_method: (file.transfer_method || TransferMethod.remote_url) as TransferMethod,
  type: file.type || '',
  url: file.url || '',
  upload_file_id: file.upload_file_id || '',
  remote_url: file.remote_url || file.url || '',
})

/** Convert one API message-file item into a display-ready `FileEntity`. */
export const processMessageFile = (file: MessageFileInput): FileEntity => {
  const [processed] = getProcessedFilesFromResponse([toFileResponse(file)])
  if (!processed)
    throw new Error('Expected getProcessedFilesFromResponse to preserve 1-to-1 item count')
  return processed
}

/** Convert API message-file items into display-ready `FileEntity` objects in a single pass. */
export const processMessageFiles = (
  files: readonly MessageFileInput[] | null | undefined,
): FileEntity[] => getProcessedFilesFromResponse((files ?? []).map(toFileResponse))

/** Convert raw message files once and partition them into question and assistant buckets. */
export const partitionMessageFiles = (
  files: readonly MessageFileInput[] | null | undefined,
  { includeUnassignedInQuestion = false }: { includeUnassignedInQuestion?: boolean } = {},
): PartitionedMessageFiles => {
  const rawFiles = files ?? []
  const allFiles = processMessageFiles(rawFiles)
  const questionFiles: FileEntity[] = []
  const answerFiles: FileEntity[] = []

  rawFiles.forEach((rawFile, index) => {
    const processedFile = allFiles[index]
    if (!processedFile) return

    if (rawFile.belongs_to === 'assistant') {
      answerFiles.push(processedFile)
    } else if (includeUnassignedInQuestion || rawFile.belongs_to === 'user') {
      questionFiles.push(processedFile)
    }
  })

  return { allFiles, questionFiles, answerFiles }
}
