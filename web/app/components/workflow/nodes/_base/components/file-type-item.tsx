'use client'
import type { FC } from 'react'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { noop } from 'es-toolkit/function'
import * as React from 'react'
import { useCallback, useId } from 'react'
import { useTranslation } from 'react-i18next'
import FileTypeIcon from '@/app/components/base/file-uploader/file-type-icon'
import { FILE_EXTS } from '@/app/components/base/prompt-editor/constants'
import TagInput from '@/app/components/base/tag-input'
import { SupportUploadFileTypes } from '../../../types'

type Props = Readonly<{
  type:
    | typeof SupportUploadFileTypes.image
    | typeof SupportUploadFileTypes.document
    | typeof SupportUploadFileTypes.audio
    | typeof SupportUploadFileTypes.video
    | typeof SupportUploadFileTypes.custom
  selected: boolean
  onToggle: (type: SupportUploadFileTypes) => void
  onCustomFileTypesChange?: (customFileTypes: string[]) => void
  customFileTypes?: string[]
  typeErrorId?: string
  customFileTypesErrorId?: string
}>

const FileTypeItem: FC<Props> = ({
  type,
  selected,
  onToggle,
  customFileTypes = [],
  onCustomFileTypesChange = noop,
  typeErrorId,
  customFileTypesErrorId,
}) => {
  const { t } = useTranslation(['appDebug'])
  const checkboxId = useId()

  const handleOnSelect = useCallback(() => {
    onToggle(type)
  }, [onToggle, type])

  const isCustomSelected = type === SupportUploadFileTypes.custom && selected

  return (
    <div
      className={cn(
        'rounded-lg border border-components-option-card-option-border bg-components-option-card-option-bg select-none',
        selected &&
          'border-[1.5px] border-components-option-card-option-selected-border bg-components-option-card-option-selected-bg',
        !selected &&
          'hover:border-components-option-card-option-border-hover hover:bg-components-option-card-option-bg-hover',
      )}
    >
      {isCustomSelected ? (
        <div>
          <div className="flex items-center border-b border-divider-subtle p-3 pb-2">
            <label htmlFor={checkboxId} className="flex grow cursor-pointer items-center">
              <FileTypeIcon className="shrink-0" type={type} size="lg" />
              <div className="mx-2 grow system-sm-medium text-text-primary">
                {t(($) => $[`variableConfig.file.${type}.name`], { ns: 'appDebug' })}
              </div>
            </label>
            <Checkbox
              id={checkboxId}
              className="shrink-0"
              checked={selected}
              onCheckedChange={handleOnSelect}
              aria-label={t(($) => $[`variableConfig.file.${type}.name`], { ns: 'appDebug' })}
              aria-invalid={typeErrorId ? true : undefined}
              aria-describedby={typeErrorId}
            />
          </div>
          <div className="p-3">
            <TagInput
              aria-label={t(($) => $['variableConfig.file.custom.name'], { ns: 'appDebug' })}
              aria-invalid={customFileTypesErrorId ? true : undefined}
              aria-describedby={customFileTypesErrorId}
              items={customFileTypes}
              onChange={onCustomFileTypesChange}
              placeholder={t(($) => $['variableConfig.file.custom.createPlaceholder'], {
                ns: 'appDebug',
              })}
            />
          </div>
        </div>
      ) : (
        <div className="flex items-center">
          <label htmlFor={checkboxId} className="flex grow cursor-pointer items-center px-3 py-2">
            <FileTypeIcon className="shrink-0" type={type} size="lg" />
            <div className="mx-2 grow">
              <div className="system-sm-medium text-text-primary">
                {t(($) => $[`variableConfig.file.${type}.name`], { ns: 'appDebug' })}
              </div>
              <div className="mt-1 system-2xs-regular-uppercase text-text-tertiary">
                {type !== SupportUploadFileTypes.custom
                  ? FILE_EXTS[type]!.join(', ')
                  : t(($) => $['variableConfig.file.custom.description'], { ns: 'appDebug' })}
              </div>
            </div>
          </label>
          <Checkbox
            id={checkboxId}
            className="me-3 shrink-0"
            checked={selected}
            onCheckedChange={handleOnSelect}
            aria-label={t(($) => $[`variableConfig.file.${type}.name`], { ns: 'appDebug' })}
            aria-invalid={typeErrorId ? true : undefined}
            aria-describedby={typeErrorId}
          />
        </div>
      )}
    </div>
  )
}

export default React.memo(FileTypeItem)
