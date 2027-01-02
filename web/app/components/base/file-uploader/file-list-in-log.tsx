import type { ReactNode } from 'react'
import type { FileAppearanceType, FileEntity } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SupportUploadFileTypes } from '@/app/components/workflow/types'
import FileImageRender from './file-image-render'
import FileTypeIcon from './file-type-icon'
import FileItem from './file-uploader-in-attachment/file-item'
import { getFileAppearanceType } from './utils'

export type LogFile = FileEntity & {
  actions?: ReactNode
  unavailableReason?: string
  appearanceType?: FileAppearanceType
}

type Props = {
  fileList: {
    varName: string
    label?: ReactNode
    list: LogFile[]
  }[]
  expandOnIconClick?: boolean
  isExpanded?: boolean
  noBorder?: boolean
  noPadding?: boolean
}

const FileListInLog = ({
  fileList,
  expandOnIconClick = false,
  isExpanded = false,
  noBorder = false,
  noPadding = false,
}: Props) => {
  const { t } = useTranslation(['appLog'])
  const [expanded, setExpanded] = useState(isExpanded)
  const detailRef = useRef<HTMLButtonElement>(null)
  if (!fileList.length) return null

  // The thumbnail and the expanded heading both disappear when activated.
  const toggleFromContent = () => {
    detailRef.current?.focus({ preventScroll: true })
    setExpanded(!expanded)
  }

  return (
    <div
      className={cn(
        'px-3 py-2',
        expanded && 'py-3',
        !noBorder && 'border-t border-divider-subtle',
        noPadding && 'p-0!',
      )}
    >
      <div className="flex justify-between gap-1">
        {expanded && (
          <button
            type="button"
            className="grow border-none bg-transparent px-0 py-1 text-start system-xs-semibold-uppercase text-text-secondary focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
            onClick={toggleFromContent}
          >
            {t(($) => $['runDetail.fileListLabel'], { ns: 'appLog' })}
          </button>
        )}
        {!expanded && (
          <div className="flex min-w-0 flex-wrap gap-1">
            {fileList
              .flatMap(({ list }) => list)
              .map((file) => {
                const { id, name, type, supportFileType, base64Url, url } = file
                const imageUrl =
                  supportFileType === SupportUploadFileTypes.image && (base64Url || url)
                const icon = imageUrl ? (
                  <FileImageRender className="size-8" imageUrl={imageUrl} />
                ) : (
                  <FileTypeIcon
                    type={file.appearanceType ?? getFileAppearanceType(name, type)}
                    size="lg"
                  />
                )
                const iconClass = !imageUrl
                  ? 'rounded-md border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg p-1.5 shadow-xs'
                  : undefined
                return (
                  <Tooltip key={id}>
                    <TooltipTrigger
                      render={
                        expandOnIconClick ? (
                          <IconButton
                            aria-label={name}
                            size="lg"
                            className={iconClass}
                            onClick={toggleFromContent}
                          >
                            <span aria-hidden>{icon}</span>
                          </IconButton>
                        ) : (
                          <div className={iconClass}>{icon}</div>
                        )
                      }
                    />
                    <TooltipContent>{name}</TooltipContent>
                  </Tooltip>
                )
              })}
          </div>
        )}
        <button
          ref={detailRef}
          type="button"
          aria-expanded={expanded}
          aria-label={t(($) => $['runDetail.fileListDetail'], { ns: 'appLog' })}
          className="flex items-center gap-1 border-none bg-transparent p-0 text-start focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
          onClick={() => setExpanded(!expanded)}
        >
          {!expanded && (
            <div className="system-xs-medium-uppercase text-text-tertiary">
              {t(($) => $['runDetail.fileListDetail'], { ns: 'appLog' })}
            </div>
          )}
          <span
            aria-hidden="true"
            className={cn(
              'i-ri-arrow-right-s-line size-4 text-text-tertiary',
              expanded && 'rotate-90',
            )}
          />
        </button>
      </div>
      {expanded && (
        <div className="flex flex-col gap-3">
          {fileList.map((item) => (
            <div key={item.varName} className="flex flex-col gap-1 system-xs-regular">
              {item.varName && (
                <div className="py-1 text-text-tertiary">{item.label ?? item.varName}</div>
              )}
              {item.list.map((file) => (
                <FileItem
                  key={file.id}
                  file={file}
                  showDeleteAction={false}
                  actions={file.actions}
                  showDownloadAction={!file.actions && !file.unavailableReason}
                  canPreview={!file.actions && !file.unavailableReason}
                  unavailableReason={file.unavailableReason}
                  appearanceType={file.appearanceType}
                />
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default FileListInLog
