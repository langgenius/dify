import { cn } from '@langgenius/dify-ui/cn'
import { useCallback, useMemo, useState } from 'react'
import FileThumb from '@/app/components/base/file-thumb'
import { Lightbox, LightboxContent, LightboxTrigger } from '@/app/components/base/lightbox'
import More from './more'

type Image = {
  name: string
  mimeType: string
  sourceUrl: string
  size: number
  extension: string
}

type ImageListProps = {
  images: Image[]
  size: 'sm' | 'md'
  limit?: number
  className?: string
  onImageError?: (image: Image) => void
}

const ImageList = ({ images, size, limit = 9, className, onImageError }: ImageListProps) => {
  const [showMore, setShowMore] = useState(false)

  const limitedImages = useMemo(() => {
    return showMore ? images : images.slice(0, limit)
  }, [images, limit, showMore])

  const handleShowMore = useCallback(() => {
    setShowMore(true)
  }, [])

  return (
    <Lightbox
      items={limitedImages.map(({ sourceUrl, name, size: fileSize }, index) => ({
        // A refetch signs every URL again, so only the position identifies an image.
        value: `${index}`,
        src: sourceUrl,
        name,
        size: fileSize,
      }))}
    >
      <div className={cn('flex flex-wrap gap-1', className)}>
        {limitedImages.map((image, index) => (
          <LightboxTrigger
            // oxlint-disable-next-line react/no-array-index-key -- The list never reorders, and a key from the signed URL would remount the thumbnail that focus returns to.
            key={index}
            value={`${index}`}
            onClick={(event) => event.stopPropagation()}
            render={<FileThumb file={image} size={size} onError={onImageError} />}
          />
        ))}
        {images.length > limit && !showMore && (
          <More count={images.length - limitedImages.length} onClick={handleShowMore} />
        )}
      </div>
      <LightboxContent />
    </Lightbox>
  )
}

export default ImageList
