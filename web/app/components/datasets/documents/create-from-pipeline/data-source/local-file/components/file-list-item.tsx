import type { CustomFile as File, FileItem } from '@/models/datasets'
import { cn } from '@langgenius/dify-ui/cn'
import { RiDeleteBinLine, RiErrorWarningFill } from '@remixicon/react'
import dynamic from 'next/dynamic'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import DocumentFileIcon from '@/app/components/datasets/common/document-file-icon'
import { getFileType } from '@/app/components/datasets/common/image-uploader/utils'
import { useResolvedTheme } from '@/features/theme/hooks'
import { formatFileSize } from '@/utils/format'
import { PROGRESS_ERROR } from '../constants'

const SimplePieChart = dynamic(() => import('@/app/components/base/simple-pie-chart'), {
  ssr: false,
})

type FileListItemProps = {
  fileItem: FileItem
  onPreview: (file: File) => void
  onRemove: (fileID: string) => void
}

const FileListItem = ({ fileItem, onPreview, onRemove }: FileListItemProps) => {
  const { t } = useTranslation(['common'])
  const theme = useResolvedTheme()
  const chartColor = useMemo(() => (theme === 'dark' ? '#5289ff' : '#296dff'), [theme])

  const isUploading = fileItem.progress >= 0 && fileItem.progress < 100
  const isError = fileItem.progress === PROGRESS_ERROR

  const handleClick = () => {
    onPreview(fileItem.file)
  }

  const handleRemove = (e: React.MouseEvent) => {
    e.stopPropagation()
    onRemove(fileItem.fileID)
  }

  return (
    <div
      onClick={handleClick}
      className={cn(
        'flex h-12 items-center rounded-lg border border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs shadow-shadow-shadow-4',
        isError && 'border-state-destructive-border bg-state-destructive-hover',
      )}
    >
      <div className="flex w-12 shrink-0 items-center justify-center">
        <DocumentFileIcon
          size="lg"
          className="shrink-0"
          name={fileItem.file.name}
          extension={getFileType(fileItem.file)}
        />
      </div>
      <div className="flex shrink grow flex-col gap-0.5">
        <div className="flex w-full">
          <div className="w-0 grow truncate text-xs text-text-secondary">{fileItem.file.name}</div>
        </div>
        <div className="w-full truncate text-2xs/3 text-text-tertiary">
          <span className="uppercase">{getFileType(fileItem.file)}</span>
          <span className="px-1 text-text-quaternary">·</span>
          <span>{formatFileSize(fileItem.file.size)}</span>
        </div>
      </div>
      <div className="flex w-16 shrink-0 items-center justify-end gap-1 pe-3">
        {isUploading && (
          <SimplePieChart
            percentage={fileItem.progress}
            stroke={chartColor}
            fill={chartColor}
            animationDuration={0}
          />
        )}
        {isError && <RiErrorWarningFill className="size-4 text-text-destructive" />}
        <button
          type="button"
          aria-label={t(($) => $['operation.delete'], { ns: 'common' })}
          className="flex size-6 items-center justify-center focus-visible:ring-2 focus-visible:ring-state-accent-solid focus-visible:outline-hidden"
          onClick={handleRemove}
        >
          <RiDeleteBinLine className="size-4 text-text-tertiary" />
        </button>
      </div>
    </div>
  )
}

export default FileListItem
