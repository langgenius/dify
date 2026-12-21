import { FileDrop, FileDropTrigger } from '@langgenius/dify-ui/file-drop'
import { memo, useId } from 'react'
import { useTranslation } from 'react-i18next'
import { ACCEPT_TYPES } from '../constants'
import { useUpload } from '../hooks/use-upload'

const ImageUploader = () => {
  const { t } = useTranslation(['dataset'])
  const tipId = useId()
  const { fileUploadConfig, handleFilesSelect } = useUpload()

  return (
    <div className="w-full">
      <FileDrop
        multiple
        expandDirectories
        accept={ACCEPT_TYPES.map((ext) => `.${ext}`).join(',')}
        onFilesSelect={handleFilesSelect}
        validate={false}
        className="flex h-16 flex-col items-center justify-center gap-1 rounded-[10px] border border-dashed border-components-dropzone-border bg-components-dropzone-bg px-4 py-3 text-text-tertiary data-dragging:border-components-dropzone-border-accent data-dragging:bg-components-dropzone-bg-accent"
      >
        <div className="flex items-center justify-center gap-x-2 system-sm-medium text-text-secondary">
          <span aria-hidden="true" className="i-ri-upload-cloud-2-line size-5 text-text-tertiary" />
          <div>
            <span>{t(($) => $['imageUploader.button'], { ns: 'dataset' })}</span>
            <FileDropTrigger
              aria-describedby={tipId}
              className="ms-1 rounded-sm text-text-accent hover:not-data-disabled:underline active:not-data-disabled:opacity-80 data-disabled:text-text-disabled"
            >
              {t(($) => $['imageUploader.browse'], { ns: 'dataset' })}
            </FileDropTrigger>
          </div>
        </div>
        <div id={tipId} className="system-xs-regular">
          {t(($) => $['imageUploader.tip'], {
            ns: 'dataset',
            size: fileUploadConfig.imageFileSizeLimit,
            supportTypes: ACCEPT_TYPES.join(', '),
            batchCount: fileUploadConfig.imageFileBatchLimit,
          })}
        </div>
      </FileDrop>
    </div>
  )
}

export default memo(ImageUploader)
