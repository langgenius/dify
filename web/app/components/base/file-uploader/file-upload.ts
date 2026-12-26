import { consoleClient } from '@/service/console'
import { uploadPublicFile } from './public-upload'

type FileUploadResponse = {
  created_at: number
  created_by: string
  extension: string
  id: string
  mime_type: string
  name: string
  preview_url: string | null
  size: number
  source_url: string
}
type FileUploadParams = {
  file: File
  onProgressCallback: (progress: number) => void
  onSuccessCallback: (res: FileUploadResponse) => void
  onErrorCallback: (error?: unknown) => void
}
type FileUpload = (v: FileUploadParams, isPublic?: boolean, trialAppId?: string) => void

export const fileUpload: FileUpload = (
  { file, onProgressCallback, onSuccessCallback, onErrorCallback },
  isPublic,
  trialAppId,
) => {
  const onUploadProgress = ({ loaded, total }: { loaded: number; total: number }) => {
    onProgressCallback(Math.floor((loaded / total) * 100))
  }
  const context = { onUploadProgress }

  let uploading: Promise<unknown>
  if (isPublic) {
    uploading = uploadPublicFile(file, onUploadProgress)
  } else if (trialAppId) {
    uploading = consoleClient.trialApps.byAppId.files.upload.post(
      { params: { app_id: trialAppId }, body: { file } },
      { context },
    )
  } else {
    uploading = consoleClient.files.upload.post({ body: { file } }, { context })
  }

  uploading
    .then((res) => {
      onSuccessCallback(res as FileUploadResponse)
    })
    .catch((error) => {
      onErrorCallback(error)
    })
}
