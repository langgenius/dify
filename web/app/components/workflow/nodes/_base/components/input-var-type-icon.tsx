'use client'
import type { FC } from 'react'
import {
  RiAlignLeft,
  RiBracesLine,
  RiCheckboxLine,
  RiCheckboxMultipleLine,
  RiFileCopy2Line,
  RiFileList2Line,
  RiHashtag,
  RiTextSnippet,
} from '@remixicon/react'
import * as React from 'react'
import { InputVarType } from '../../../types'

type Props = Readonly<{
  className?: string
  type: InputVarType
}>

const ICON_MAP: Partial<Record<InputVarType, React.ComponentType<{ className?: string }>>> = {
  [InputVarType.textInput]: RiTextSnippet,
  [InputVarType.paragraph]: RiAlignLeft,
  [InputVarType.select]: RiCheckboxMultipleLine,
  [InputVarType.number]: RiHashtag,
  [InputVarType.checkbox]: RiCheckboxLine,
  [InputVarType.jsonObject]: RiBracesLine,
  [InputVarType.singleFile]: RiFileList2Line,
  [InputVarType.multiFiles]: RiFileCopy2Line,
}

const InputVarTypeIcon: FC<Props> = ({ className, type }) => {
  const Icon = ICON_MAP[type] || RiTextSnippet
  return <Icon className={className} />
}
export default React.memo(InputVarTypeIcon)
