import type { FileTypeSelectOption } from './types'
import * as React from 'react'
import Badge from '@/app/components/base/badge'
import InputTypeIcon from './input-type-icon'

type OptionProps = {
  option: FileTypeSelectOption
}

const Option = ({ option }: OptionProps) => {
  return (
    <>
      <InputTypeIcon type={option.value} />
      <span className="grow px-1">{option.label}</span>
      <Badge text={option.type} uppercase={false} />
    </>
  )
}

export default React.memo(Option)
