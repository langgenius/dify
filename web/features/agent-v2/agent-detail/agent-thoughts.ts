import type { MessageFile } from '@dify/contracts/api/console/agent/types.gen'
import type { TransferMethod } from '@/types/app'
import type { FileResponse } from '@/types/workflow'

export const toAgentMessageFileResponse = (file: MessageFile): FileResponse => ({
  related_id: file.id ?? file.upload_file_id,
  extension: '',
  filename: file.filename,
  size: file.size ?? 0,
  mime_type: file.mime_type ?? '',
  transfer_method: file.transfer_method as TransferMethod,
  type: file.type,
  url: file.url ?? '',
  upload_file_id: file.upload_file_id ?? '',
  remote_url: file.url ?? '',
})
