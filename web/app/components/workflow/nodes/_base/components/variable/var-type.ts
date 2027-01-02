import type { Field as StructField } from '@/app/components/workflow/nodes/llm/types'
import { InputVarType, VarType } from '@/app/components/workflow/types'
import { Type } from '../../../llm/types'

const INPUT_VAR_TYPE_TO_VAR_TYPE: Partial<Record<InputVarType, VarType>> = {
  [InputVarType.number]: VarType.number,
  [InputVarType.checkbox]: VarType.boolean,
  [InputVarType.singleFile]: VarType.file,
  [InputVarType.multiFiles]: VarType.arrayFile,
  [InputVarType.jsonObject]: VarType.object,
}

export const inputVarTypeToVarType = (type: InputVarType): VarType => {
  return INPUT_VAR_TYPE_TO_VAR_TYPE[type] || VarType.string
}

const normalizeStructFieldType = (type: unknown): string | undefined => {
  if (Array.isArray(type))
    return type.find((item) => typeof item === 'string' && item !== 'null') ?? type[0]
  return typeof type === 'string' ? type : undefined
}

export const structFieldToVarType = (field?: StructField): VarType => {
  if (!field) return VarType.string
  if (field.schemaType === 'file') return VarType.file

  const normalizedType = normalizeStructFieldType(field.type)
  if (normalizedType === Type.array) {
    const itemField = Array.isArray(field.items) ? field.items[0] : field.items
    if (!itemField) return VarType.array
    if (itemField.schemaType === 'file') return VarType.arrayFile

    const itemType = normalizeStructFieldType(itemField.type)
    switch (itemType) {
      case 'string':
        return VarType.arrayString
      case 'number':
      case 'integer':
        return VarType.arrayNumber
      case 'boolean':
        return VarType.arrayBoolean
      case 'object':
        return VarType.arrayObject
      case 'file':
        return VarType.arrayFile
      default:
        return VarType.array
    }
  }

  switch (normalizedType) {
    case 'string':
      return VarType.string
    case 'number':
      return VarType.number
    case 'integer':
      return VarType.integer
    case 'boolean':
      return VarType.boolean
    case 'object':
      return VarType.object
    case 'file':
      return VarType.file
    case 'array[string]':
      return VarType.arrayString
    case 'array[number]':
    case 'array[integer]':
      return VarType.arrayNumber
    case 'array[boolean]':
      return VarType.arrayBoolean
    case 'array[object]':
      return VarType.arrayObject
    case 'array[file]':
      return VarType.arrayFile
    case 'array[any]':
      return VarType.arrayAny
    default:
      return VarType.string
  }
}

const VAR_TYPE_TO_STRUCT_TYPE: Partial<Record<VarType, Type>> = {
  [VarType.string]: Type.string,
  [VarType.number]: Type.number,
  [VarType.boolean]: Type.boolean,
  [VarType.object]: Type.object,
  [VarType.array]: Type.array,
  [VarType.arrayString]: Type.array,
  [VarType.arrayNumber]: Type.array,
  [VarType.arrayObject]: Type.array,
  [VarType.arrayFile]: Type.array,
}

export const varTypeToStructType = (type: VarType): Type => {
  return VAR_TYPE_TO_STRUCT_TYPE[type] || Type.string
}
