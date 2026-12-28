import type { CheckboxProps } from '@langgenius/dify-ui/checkbox'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type AddAnotherProps = Required<Pick<CheckboxProps, 'checked' | 'onCheckedChange'>> & {
  className?: string
}

const AddAnother = ({ className, checked, onCheckedChange }: AddAnotherProps) => {
  const { t } = useTranslation(['datasetDocuments'])

  return (
    <label className={cn('flex cursor-pointer items-center gap-x-1 ps-1', className)}>
      <Checkbox
        key="add-another-checkbox"
        className="shrink-0"
        checked={checked}
        onCheckedChange={onCheckedChange}
      />
      <span className="system-xs-medium text-text-tertiary">
        {t(($) => $['segment.addAnother'], { ns: 'datasetDocuments' })}
      </span>
    </label>
  )
}

export default memo(AddAnother)
