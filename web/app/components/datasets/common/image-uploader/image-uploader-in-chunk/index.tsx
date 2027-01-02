import type { FileEntity } from '../types'
import { cn } from '@langgenius/dify-ui/cn'
import { Lightbox, LightboxContent } from '@/app/components/base/lightbox'
import { useUpload } from '../hooks/use-upload'
import { FileContextProvider } from '../provider'
import { useFileStoreWithSelector } from '../store'
import ImageInput from './image-input'
import FileItem from './image-item'

type ImageUploaderInChunkProps = {
  disabled?: boolean
  className?: string
}
const ImageUploaderInChunk = ({ disabled, className }: ImageUploaderInChunkProps) => {
  const files = useFileStoreWithSelector((s) => s.files)

  const { handleRemoveFile, handleReUploadFile } = useUpload()

  return (
    <div className={cn('w-full', className)}>
      {!disabled && <ImageInput />}
      <Lightbox
        items={files.map((file) => ({
          value: file.id,
          src: file.base64Url || file.sourceUrl || '',
          name: file.name,
          size: file.size,
        }))}
      >
        <div className="flex flex-wrap gap-2 py-1">
          {files.map((file) => (
            <FileItem
              key={file.id}
              file={file}
              showDeleteAction={!disabled}
              onRemove={handleRemoveFile}
              onReUpload={handleReUploadFile}
            />
          ))}
        </div>
        <LightboxContent />
      </Lightbox>
    </div>
  )
}

type ImageUploaderInChunkWrapperProps = {
  value?: FileEntity[]
  onChange: (files: FileEntity[]) => void
} & ImageUploaderInChunkProps

const ImageUploaderInChunkWrapper = ({
  value,
  onChange,
  ...props
}: ImageUploaderInChunkWrapperProps) => {
  return (
    <FileContextProvider value={value} onChange={onChange}>
      <ImageUploaderInChunk {...props} />
    </FileContextProvider>
  )
}

export default ImageUploaderInChunkWrapper
