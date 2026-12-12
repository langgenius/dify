export const LOG_EXPORT_DOWNLOAD_ERROR_PARAM = 'export_download_error'

const LOG_EXPORT_DOWNLOAD_ERROR_CODES = ['expired', 'not_ready', 'forbidden', 'failed'] as const

export type LogExportDownloadErrorCode = (typeof LOG_EXPORT_DOWNLOAD_ERROR_CODES)[number]

export function isLogExportDownloadErrorCode(value: string): value is LogExportDownloadErrorCode {
  return (LOG_EXPORT_DOWNLOAD_ERROR_CODES as readonly string[]).includes(value)
}
