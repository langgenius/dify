import type { Var } from '@/app/components/workflow/types'
import { VarType } from '@/app/components/workflow/types'

const TEXT_VAR_TYPES: readonly VarType[] = [
  VarType.string,
  VarType.number,
  VarType.integer,
  VarType.secret,
]

export const isTextVarType = (type: VarType) => TEXT_VAR_TYPES.includes(type)

export const isTextVar = (varPayload: Var) => isTextVarType(varPayload.type)

export const isTextOrFileVar = (varPayload: Var) =>
  isTextVar(varPayload) || varPayload.type === VarType.file || varPayload.type === VarType.arrayFile
