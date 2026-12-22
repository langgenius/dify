import type { MouseEvent } from 'react'
import type { OnlineDriveFile } from '@/models/pipeline'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Radio } from '@langgenius/dify-ui/radio-group'
import { memo, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { formatFileSize } from '@/utils/format'
import FileIcon from './file-icon'

type ItemProps = {
  file: OnlineDriveFile
  isSelected: boolean
  disabled?: boolean
  isMultipleChoice?: boolean
  onSelect: (file: OnlineDriveFile) => void
  onOpen: (file: OnlineDriveFile) => void
}

const Item = ({
  file,
  isSelected,
  disabled = false,
  isMultipleChoice = true,
  onSelect,
  onOpen,
}: ItemProps) => {
  const { t } = useTranslation(['datasetPipeline'])
  const { name, type, size } = file

  const isBucket = type === 'bucket'
  const isFolder = type === 'folder'

  const disabledTip = t(($) => $['onlineDrive.notSupportedFileType'], { ns: 'datasetPipeline' })

  const handleCheckboxSelect = useCallback(() => {
    onSelect(file)
  }, [file, onSelect])

  const handleClickItem = useCallback(
    (e: MouseEvent<HTMLButtonElement>) => {
      e.stopPropagation()
      if (disabled) return
      if (isBucket || isFolder) {
        onOpen(file)
        return
      }
      onSelect(file)
    },
    [disabled, file, isBucket, isFolder, onOpen, onSelect],
  )

  return (
    <div className="flex items-center gap-2 rounded-md px-2 py-0.75 hover:bg-state-base-hover">
      {!isBucket && isMultipleChoice && (
        <Checkbox
          className="shrink-0"
          disabled={disabled}
          checked={isSelected}
          aria-label={name}
          onCheckedChange={() => handleCheckboxSelect()}
        />
      )}
      {!isBucket && !isMultipleChoice && (
        <Radio className="shrink-0" disabled={disabled} value={file.id} aria-label={name} />
      )}
      {disabled ? (
        <Popover>
          <PopoverTrigger
            openOnHover
            aria-label={disabledTip}
            className="flex grow items-center gap-x-1 overflow-hidden border-0 bg-transparent p-0 py-0.5 text-start opacity-30"
          >
            <FileIcon type={type} fileName={name} className="shrink-0 transform-gpu" />
            <span className="grow truncate system-sm-medium text-text-secondary" title={name}>
              {name}
            </span>
            {!isFolder && typeof size === 'number' && (
              <span className="shrink-0 system-xs-regular text-text-tertiary">
                {formatFileSize(size)}
              </span>
            )}
          </PopoverTrigger>
          <PopoverContent
            side="top"
            align="end"
            className="px-3 py-2 system-xs-regular text-text-tertiary"
          >
            {disabledTip}
          </PopoverContent>
        </Popover>
      ) : (
        <button
          type="button"
          className="flex min-w-0 grow items-center gap-x-1 overflow-hidden rounded-sm border-0 bg-transparent p-0 py-0.5 text-start outline-hidden focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
          onClick={handleClickItem}
        >
          <FileIcon type={type} fileName={name} className="shrink-0 transform-gpu" />
          <span className="grow truncate system-sm-medium text-text-secondary" title={name}>
            {name}
          </span>
          {!isFolder && typeof size === 'number' && (
            <span className="shrink-0 system-xs-regular text-text-tertiary">
              {formatFileSize(size)}
            </span>
          )}
        </button>
      )}
    </div>
  )
}

export default memo(Item)
