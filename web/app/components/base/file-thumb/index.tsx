import type { VariantProps } from 'class-variance-authority'
import type { MouseEvent } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { cva } from 'class-variance-authority'
import { memo, useCallback } from 'react'
import FileTypeIcon from '@/app/components/base/file-uploader/file-type-icon'
import { getFileAppearanceType } from '@/app/components/base/file-uploader/utils'
import ImageRender from './image-render'

const fileThumbVariants = cva('flex items-center justify-center', {
  variants: {
    size: {
      sm: 'size-6',
      md: 'size-8',
    },
  },
  defaultVariants: {
    size: 'sm',
  },
})

export type FileEntity = {
  name: string
  size: number
  extension: string
  mimeType: string
  sourceUrl: string
}

type FileThumbProps = {
  file: FileEntity
  className?: string
  onClick?: (file: FileEntity) => void
  onError?: (file: FileEntity) => void
} & VariantProps<typeof fileThumbVariants>

const FileThumb = ({ file, size, className, onClick, onError }: FileThumbProps) => {
  const { name, mimeType, sourceUrl } = file
  const isImage = mimeType.startsWith('image/')

  const handleClick = useCallback(
    (e: MouseEvent<HTMLButtonElement>) => {
      e.stopPropagation()
      e.preventDefault()
      onClick?.(file)
    },
    [onClick, file],
  )

  const handleError = useCallback(() => {
    onError?.(file)
  }, [file, onError])

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            aria-label={name}
            className={cn(
              fileThumbVariants({ size, className }),
              'border-0 bg-transparent p-0',
              isImage
                ? 'p-px'
                : 'rounded-md border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs hover:bg-components-panel-on-panel-item-bg-alt',
            )}
            onClick={handleClick}
          >
            {isImage ? (
              <ImageRender sourceUrl={sourceUrl} name={name} onError={handleError} />
            ) : (
              <FileTypeIcon type={getFileAppearanceType(name, mimeType)} size="sm" />
            )}
          </button>
        }
      />
      <TooltipContent>{name}</TooltipContent>
    </Tooltip>
  )
}

export default memo(FileThumb)
