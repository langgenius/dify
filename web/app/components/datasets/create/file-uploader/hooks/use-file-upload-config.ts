import { useQuery } from '@tanstack/react-query'
import { consoleQuery } from '@/service/console'

export type FileUploadConfig = {
  file_size_limit: number
  batch_count_limit: number
  file_upload_limit: number
}

export const useFileUploadConfig = (supportBatchUpload: boolean): FileUploadConfig => {
  const { data } = useQuery(consoleQuery.files.upload.get.queryOptions())
  return {
    file_size_limit: data?.knowledge_file_size_limit ?? data?.file_size_limit ?? 15,
    batch_count_limit: supportBatchUpload ? (data?.batch_count_limit ?? 5) : 1,
    file_upload_limit: supportBatchUpload ? (data?.file_upload_limit ?? 5) : 1,
  }
}
