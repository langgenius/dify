import type { FileTypeSelectOption } from './types'
import { Badge } from '@langgenius/dify-ui/badge'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import InputTypeIcon from './input-type-icon'

type TriggerProps = {
  option: FileTypeSelectOption | undefined
}

const Trigger = ({ option }: TriggerProps) => {
  const { t } = useTranslation(['common'])

  if (!option)
    return (
      <span className="min-w-0 grow truncate p-1">
        {t(($) => $['placeholder.select'], { ns: 'common' })}
      </span>
    )

  return (
    <span className="flex min-w-0 grow items-center gap-x-0.5">
      <InputTypeIcon type={option.value} />
      <span className="min-w-0 grow truncate p-1">{option.label}</span>
      <Badge size="md">{option.type}</Badge>
    </span>
  )
}

export default memo(Trigger)
