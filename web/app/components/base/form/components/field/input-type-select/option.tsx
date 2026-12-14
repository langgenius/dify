import type { FileTypeSelectOption } from './types'
import { Badge } from '@langgenius/dify-ui/badge'
import { memo } from 'react'
import InputTypeIcon from './input-type-icon'

type OptionProps = {
  option: FileTypeSelectOption
}

const Option = ({ option }: OptionProps) => {
  return (
    <>
      <InputTypeIcon type={option.value} />
      <span className="grow px-1">{option.label}</span>
      <Badge size="md">{option.type}</Badge>
    </>
  )
}

export default memo(Option)
