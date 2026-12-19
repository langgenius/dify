import type { Var } from '@/app/components/workflow/types'
import { VarType } from '@/app/components/workflow/types'

export const isNumberVarType = (type?: VarType): boolean =>
  type === VarType.number || type === VarType.integer

export const isNumberVar = (varPayload: Pick<Var, 'type'>): boolean =>
  isNumberVarType(varPayload.type)
