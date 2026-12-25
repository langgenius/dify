export type LogExportDownloadErrorCode = 'expired' | 'not_ready' | 'forbidden' | 'failed'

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

export function logExportDownloadErrorKey(
  code: LogExportDownloadErrorCode,
): LogExportDownloadErrorTranslationKey {
  return downloadErrorTranslationKeyMap[code]
}
