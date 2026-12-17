import type { FileAppearanceType } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { cva } from 'class-variance-authority'
import { memo } from 'react'
import { FileAppearanceTypeEnum } from './types'

const FILE_TYPE_VARIANTS = {
  [FileAppearanceTypeEnum.pdf]: 'i-ri-file-pdf-2-fill text-[#EA3434]',
  [FileAppearanceTypeEnum.image]: 'i-ri-file-image-fill text-[#00B2EA]',
  [FileAppearanceTypeEnum.video]: 'i-ri-file-video-fill text-[#844FDA]',
  [FileAppearanceTypeEnum.audio]: 'i-ri-file-music-fill text-[#FF3093]',
  [FileAppearanceTypeEnum.document]: 'i-ri-file-text-fill text-[#6F8BB5]',
  [FileAppearanceTypeEnum.code]: 'i-ri-file-code-fill text-[#BCC0D1]',
  [FileAppearanceTypeEnum.markdown]: 'i-ri-markdown-fill text-[#309BEC]',
  [FileAppearanceTypeEnum.custom]: 'i-ri-file-3-fill text-[#BCC0D1]',
  [FileAppearanceTypeEnum.excel]: 'i-ri-file-excel-fill text-[#01AC49]',
  [FileAppearanceTypeEnum.word]: 'i-ri-file-word-fill text-[#2684FF]',
  [FileAppearanceTypeEnum.ppt]: 'i-ri-file-ppt-2-fill text-[#FF650F]',
  [FileAppearanceTypeEnum.gif]: 'i-ri-file-gif-fill text-[#00B2EA]',
} satisfies Record<FileAppearanceType, string>

const fileTypeIconVariants = cva('shrink-0', {
  variants: {
    type: FILE_TYPE_VARIANTS,
    size: {
      sm: 'size-4',
      md: 'size-[18px]',
      lg: 'size-5',
      xl: 'size-6',
    },
  },
  defaultVariants: {
    type: FileAppearanceTypeEnum.document,
    size: 'sm',
  },
})

type FileTypeIconProps = {
  type: FileAppearanceType
  size?: 'sm' | 'md' | 'lg' | 'xl'
  className?: string
}

const FileTypeIcon = ({ type, size = 'sm', className }: FileTypeIconProps) => {
  const resolvedType = type in FILE_TYPE_VARIANTS ? type : FileAppearanceTypeEnum.document

  return (
    <span
      aria-hidden="true"
      className={cn(fileTypeIconVariants({ type: resolvedType, size }), className)}
    />
  )
}

export default memo(FileTypeIcon)
