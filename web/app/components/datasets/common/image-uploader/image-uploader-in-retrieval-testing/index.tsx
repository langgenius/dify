import type { FileEntity } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { FileDrop } from '@langgenius/dify-ui/file-drop'
import { useTranslation } from 'react-i18next'
import { Lightbox, LightboxContent } from '@/app/components/base/lightbox'
import { ACCEPT_TYPES } from '../constants'
import { useUpload } from '../hooks/use-upload'
import { FileContextProvider } from '../provider'
import { useFileStoreWithSelector } from '../store'
import ImageInput from './image-input'
import ImageItem from './image-item'

type ImageUploaderInRetrievalTestingProps = {
  textArea: React.ReactNode
  actionButton: React.ReactNode
  showUploader?: boolean
  className?: string
  actionAreaClassName?: string
}
const ImageUploaderInRetrievalTesting = ({
  textArea,
  actionButton,
  showUploader = true,
  className,
  actionAreaClassName,
}: ImageUploaderInRetrievalTestingProps) => {
  const { t } = useTranslation(['datasetHitTesting'])
  const files = useFileStoreWithSelector((s) => s.files)
  const { handleFilesSelect, handleRemoveFile, handleReUploadFile } = useUpload()

  return (
    <FileDrop
      multiple
      expandDirectories
      disabled={!showUploader}
      accept={ACCEPT_TYPES.map((ext) => `.${ext}`).join(',')}
      onFilesSelect={handleFilesSelect}
      validate={false}
      className={cn('group/file-drop relative flex w-full flex-col', className)}
    >
      <div className="pointer-events-none absolute inset-0.5 z-10 hidden items-center justify-center rounded-lg border-[1.5px] border-dashed border-components-dropzone-border-accent bg-components-dropzone-bg-accent group-data-dragging/file-drop:flex">
        <div>{t(($) => $['imageUploader.dropZoneTip'], { ns: 'datasetHitTesting' })}</div>
      </div>
      {textArea}
      {showUploader && !!files.length && (
        <Lightbox
          items={files.map((file) => ({
            value: file.id,
            src: file.base64Url || file.sourceUrl || '',
            name: file.name,
            size: file.size,
          }))}
        >
          <div className="flex flex-wrap gap-1 bg-background-default px-4 py-2">
            {files.map((file) => (
              <ImageItem
                key={file.id}
                file={file}
                showDeleteAction
                onRemove={handleRemoveFile}
                onReUpload={handleReUploadFile}
              />
            ))}
          </div>
          <LightboxContent />
        </Lightbox>
      )}
      <div
        className={cn(
          'flex',
          showUploader ? 'justify-between' : 'justify-end',
          actionAreaClassName,
        )}
      >
        {showUploader && <ImageInput />}
        {actionButton}
      </div>
    </FileDrop>
  )
}

type ImageUploaderInRetrievalTestingWrapperProps = {
  value?: FileEntity[]
  onChange: (files: FileEntity[]) => void
} & ImageUploaderInRetrievalTestingProps

const ImageUploaderInRetrievalTestingWrapper = ({
  value,
  onChange,
  ...props
}: ImageUploaderInRetrievalTestingWrapperProps) => {
  return (
    <FileContextProvider value={value} onChange={onChange}>
      <ImageUploaderInRetrievalTesting {...props} />
    </FileContextProvider>
  )
}

export default ImageUploaderInRetrievalTestingWrapper
