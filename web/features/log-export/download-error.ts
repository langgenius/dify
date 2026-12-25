export const LOG_EXPORT_DOWNLOAD_ERROR_PARAM = 'export_download_error'

const LOG_EXPORT_DOWNLOAD_ERROR_CODES = ['expired', 'not_ready', 'forbidden', 'failed'] as const

export type LogExportDownloadErrorCode = (typeof LOG_EXPORT_DOWNLOAD_ERROR_CODES)[number]

export type LogExportDownloadErrorTranslationKey =
  | 'export.downloadExpired'
  | 'export.downloadNotReady'
  | 'export.downloadForbidden'
  | 'export.downloadFailed'

const downloadErrorTranslationKeyMap: Record<
  LogExportDownloadErrorCode,
  LogExportDownloadErrorTranslationKey
> = {
  expired: 'export.downloadExpired',
  not_ready: 'export.downloadNotReady',
  forbidden: 'export.downloadForbidden',
  failed: 'export.downloadFailed',
}

export function isLogExportDownloadErrorCode(value: string): value is LogExportDownloadErrorCode {
  return (LOG_EXPORT_DOWNLOAD_ERROR_CODES as readonly string[]).includes(value)
}

export function logExportDownloadErrorKey(
  code: LogExportDownloadErrorCode,
): LogExportDownloadErrorTranslationKey {
  return downloadErrorTranslationKeyMap[code]
}
