import type { ReactNode } from 'react'
import type { inputType } from '@/hooks/use-metadata'
import { cn } from '@langgenius/dify-ui/cn'
import { Input } from '@langgenius/dify-ui/input'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { Textarea } from '@langgenius/dify-ui/textarea'
import { useTranslation } from 'react-i18next'
import { getTextWidthWithCanvas } from '@/utils'
import s from '../style.module.css'

type FieldInfoProps = {
  label: string
  value?: string
  valueIcon?: ReactNode
  displayedValue?: string
  defaultValue?: string
  showEdit?: boolean
  inputType?: inputType
  selectOptions?: Array<{ value: string; name: string }>
  onUpdate?: (v: string) => void
}

const EMPTY_SELECT_OPTIONS: NonNullable<FieldInfoProps['selectOptions']> = []

const FieldInfo = ({
  label,
  value = '',
  valueIcon,
  displayedValue = '',
  defaultValue,
  showEdit = false,
  inputType = 'input',
  selectOptions = EMPTY_SELECT_OPTIONS,
  onUpdate,
}: FieldInfoProps) => {
  const { t } = useTranslation(['datasetDocuments'])
  const textNeedWrap = getTextWidthWithCanvas(displayedValue) > 190
  const editAlignTop = showEdit && inputType === 'textarea'
  const readAlignTop = !showEdit && textNeedWrap
  const selectedOption = selectOptions.find((option) => option.value === value)

  const renderContent = () => {
    if (!showEdit) return displayedValue

    if (inputType === 'select') {
      return (
        <Select
          value={selectedOption?.value ?? null}
          onValueChange={(nextValue) => {
            if (!nextValue) return
            onUpdate?.(nextValue)
          }}
        >
          <SelectTrigger aria-label={label} className={cn(s.select, s.selectWrapper)}>
            <SelectValue>
              {selectedOption?.name ??
                `${t(($) => $['metadata.placeholder.select'], { ns: 'datasetDocuments' })}${label}`}
            </SelectValue>
            <SelectIcon />
          </SelectTrigger>
          <SelectContent>
            {selectOptions.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                <SelectItemText>{option.name}</SelectItemText>
                <SelectItemIndicator />
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )
    }

    if (inputType === 'textarea') {
      return (
        <Textarea
          aria-label={label}
          size="sm"
          value={value}
          onValueChange={(nextValue) => onUpdate?.(nextValue)}
          placeholder={`${t(($) => $['metadata.placeholder.add'], { ns: 'datasetDocuments' })}${label}`}
          className="field-sizing-content max-h-24 min-h-9 resize-none"
        />
      )
    }

    return (
      <Input
        aria-label={label}
        onValueChange={(nextValue) => onUpdate?.(nextValue)}
        value={value}
        defaultValue={defaultValue}
        placeholder={`${t(($) => $['metadata.placeholder.add'], { ns: 'datasetDocuments' })}${label}`}
      />
    )
  }

  return (
    <div
      className={cn(
        'flex min-h-5 items-center gap-1 py-0.5 text-xs',
        editAlignTop && 'items-start!',
        readAlignTop && 'items-start! pt-1',
      )}
    >
      <div
        className={cn(
          'w-50 shrink-0 overflow-hidden text-ellipsis whitespace-nowrap text-text-tertiary',
          editAlignTop && 'pt-1',
        )}
      >
        {label}
      </div>
      <div className="flex min-w-0 grow items-center gap-1 text-text-secondary">
        {valueIcon}
        {renderContent()}
      </div>
    </div>
  )
}

export default FieldInfo
