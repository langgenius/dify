import { isTextVarType } from '@/app/components/workflow/nodes/_base/components/variable/text-var-types'
import { VarType } from '@/app/components/workflow/types'

const HTTP_BODY_EXTRA_VARIABLE_TYPES: readonly VarType[] = [
  VarType.object,
  VarType.arrayNumber,
  VarType.arrayString,
  VarType.arrayObject,
]

export const isSupportedHttpBodyVariable = (type: VarType) => {
  return isTextVarType(type) || HTTP_BODY_EXTRA_VARIABLE_TYPES.includes(type)
}
