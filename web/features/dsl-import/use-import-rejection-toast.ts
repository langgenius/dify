import type { FileDropRejection } from '@langgenius/dify-ui/file-drop'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'

/** Reports files a DSL `FileDrop` rejected: too many files, or a type outside `accept`. */
export function useImportRejectionToast(accept: string) {
  // Only read when files are rejected, so the namespaces need not suspend the drop area.
  const { t } = useTranslation(['app', 'datasetCreation'], { useSuspense: false })

  return (rejections: FileDropRejection[]) => {
    toast.error(
      rejections.some(({ reason }) => reason === 'count')
        ? t(($) => $['stepOne.uploader.validation.count'], { ns: 'datasetCreation' })
        : t(($) => $['dslUploader.invalidFileType'], {
            ns: 'app',
            types: accept.replaceAll(',', ', '),
          }),
    )
  }
}
