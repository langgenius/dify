import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import * as React from 'react'
import { useTranslation } from 'react-i18next'
import { FileDropTrigger } from '@/app/components/base/file-drop'
import { useImageUploadConfig } from '../hooks/use-upload'
import { useFileStoreWithSelector } from '../store'

const ImageUploader = () => {
  const { t } = useTranslation(['datasetHitTesting'])
  const files = useFileStoreWithSelector((s) => s.files)
  const fileUploadConfig = useImageUploadConfig()

  return (
    <div>
      <div className="flex flex-wrap gap-1">
        <Tooltip disabled={files.length === 0}>
          <TooltipTrigger
            render={
              <FileDropTrigger
                aria-label={t(($) => $['imageUploader.tooltip'], {
                  ns: 'datasetHitTesting',
                  size: fileUploadConfig.imageFileSizeLimit,
                  batchCount: fileUploadConfig.imageFileBatchLimit,
                })}
                className="group flex items-center gap-x-2 text-start focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
              />
            }
          >
            <div className="flex size-8 items-center justify-center rounded-lg border border-dashed border-components-dropzone-border bg-components-button-tertiary-bg group-hover:bg-components-button-tertiary-bg-hover">
              <span aria-hidden="true" className="i-ri-image-add-line size-4 text-text-tertiary" />
            </div>
            {files.length === 0 && (
              <span className="system-sm-regular text-text-quaternary group-hover:text-text-tertiary">
                {t(($) => $['imageUploader.tip'], {
                  ns: 'datasetHitTesting',
                  size: fileUploadConfig.imageFileSizeLimit,
                  batchCount: fileUploadConfig.imageFileBatchLimit,
                })}
              </span>
            )}
          </TooltipTrigger>
          <TooltipContent sideOffset={4}>
            {t(($) => $['imageUploader.tooltip'], {
              ns: 'datasetHitTesting',
              size: fileUploadConfig.imageFileSizeLimit,
              batchCount: fileUploadConfig.imageFileBatchLimit,
            })}
          </TooltipContent>
        </Tooltip>
      </div>
    </div>
  )
}

export default React.memo(ImageUploader)
