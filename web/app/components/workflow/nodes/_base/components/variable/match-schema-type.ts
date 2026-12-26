import type { SchemaDefinitionItemResponse } from '@dify/contracts/api/console/spec/types.gen'

export type AnyObj = object | null

const isObj = (x: unknown): x is Record<string, unknown> => x !== null && typeof x === 'object'

const hasTypeKey = (obj: Record<string, unknown>): boolean => {
  for (const key in obj) {
    if (key === 'type') return true
    if (isObj(obj[key]) && hasTypeKey(obj[key])) return true
  }
  return false
}

// only compare type in object
function matchTheSchemaType(scheme: AnyObj, target: AnyObj): boolean {
  const isMatch = (schema: unknown, t: unknown): boolean => {
    const oSchema = isObj(schema)
    const oT = isObj(t)
    if (!oSchema && !oT) return true
    if (!oSchema) return !hasTypeKey(t as Record<string, unknown>)
    if (!oT) return !hasTypeKey(schema)
    // check current `type`
    const tx = schema.type
    const ty = t.type
    const isTypeValueObj = isObj(tx)

    if (!isTypeValueObj) {
      // caution: type can be object, so that it would not be compare by value
      if (tx !== ty) return false
    }

    // recurse into all keys
    const keys = new Set([...Object.keys(schema), ...Object.keys(t)])
    for (const k of keys) {
      if (k === 'type' && !isTypeValueObj) continue // already checked
      if (!isMatch(schema[k], t[k])) return false
    }
    return true
  }

  return isMatch(scheme, target)
}

export const getMatchedSchemaType = (
  obj: AnyObj,
  schemaTypeDefinitions?: SchemaDefinitionItemResponse[],
): string => {
  if (!schemaTypeDefinitions || obj === undefined || obj === null) return ''
  const matched = schemaTypeDefinitions.find((def) => matchTheSchemaType(obj, def.schema))
  return matched ? matched.name : ''
}

export default matchTheSchemaType
