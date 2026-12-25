import { cn } from '@langgenius/dify-ui/cn'
import { memo, useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Lightbox, LightboxContent, LightboxTrigger } from '@/app/components/base/lightbox'

type Props = {
  srcs: string[]
  onPreviewOpenChange?: (open: boolean) => void
}

const getWidthStyle = (imgNum: number) => {
  if (imgNum === 1) {
    return {
      maxWidth: '100%',
    }
  }

  if (imgNum === 2 || imgNum === 4) {
    return {
      width: 'calc(50% - 4px)',
    }
  }

  return {
    width: 'calc(33.3333% - 5.3333px)',
  }
}

const ImageGallery = ({ srcs, onPreviewOpenChange }: Props) => {
  const { t } = useTranslation(['common'])
  const [isPreviewOpen, setIsPreviewOpen] = useState(false)
  const [failedSrcs, setFailedSrcs] = useState<string[]>([])

  // Synchronize embedding surfaces with the preview's lifetime, including
  // navigation that unmounts the gallery before the preview is dismissed.
  useEffect(() => {
    if (!isPreviewOpen || !onPreviewOpenChange) return

    onPreviewOpenChange(true)
    const handlePageHide = () => onPreviewOpenChange(false)
    const handlePageShow = () => onPreviewOpenChange(true)
    window.addEventListener('pagehide', handlePageHide)
    window.addEventListener('pageshow', handlePageShow)
    return () => {
      window.removeEventListener('pagehide', handlePageHide)
      window.removeEventListener('pageshow', handlePageShow)
      onPreviewOpenChange(false)
    }
  }, [isPreviewOpen, onPreviewOpenChange])

  const imgNum = srcs.length
  const imgStyle = getWidthStyle(imgNum)
  const items = srcs
    .map((src, index) => ({ value: `${index}`, src }))
    .filter(({ src }) => src && !failedSrcs.includes(src))

  return (
    <Lightbox items={items} open={isPreviewOpen} onOpenChange={setIsPreviewOpen}>
      <div
        className={cn('flex flex-wrap gap-2', items.length > 0 && 'pb-2')}
        data-testid="image-gallery"
      >
        {srcs.map((src, index) =>
          !src || failedSrcs.includes(src) ? null : (
            <LightboxTrigger
              key={index}
              value={`${index}`}
              className="max-h-50 appearance-none overflow-hidden rounded-lg border-0 bg-transparent p-0 leading-0"
              style={imgStyle}
              aria-label={t(($) => $['imageGallery.previewImage'], {
                index: index + 1,
                total: imgNum,
              })}
            >
              <img
                className={cn(
                  'block max-h-50 object-contain object-center',
                  imgNum === 1 ? 'w-auto max-w-full' : 'w-full',
                )}
                src={src}
                alt=""
                data-testid="gallery-image" // Added for testing
                onError={() => setFailedSrcs((current) => [...current, src])}
              />
            </LightboxTrigger>
          ),
        )}
      </div>
      <LightboxContent />
    </Lightbox>
  )
}

export default memo(ImageGallery)
