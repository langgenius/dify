import type { UploadScanFeedbackExtension } from '@dify/web-sdk/extensions'
import type { FileScanFailure } from './scan-failure'
import { useTranslation } from 'react-i18next'
import { fileScanFailureMessage } from './scan-failure'

export const fileScanUploadFeedback: UploadScanFeedbackExtension = {
  useFeedback: () => {
    const { t } = useTranslation(['fileScan'])
    return {
      scanningLabel: t(($) => $['upload.scanning']),
      someFilesNotAddedLabel: t(($) => $['upload.someFilesNotAdded']),
      formatFailure: (failure) => fileScanFailureMessage(t, failure as FileScanFailure),
      retryFileLabel: (fileName) => t(($) => $['upload.retryFile'], { file: fileName }),
    }
  },
}
