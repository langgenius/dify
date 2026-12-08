import type { FormSchema, SchemaFormValues } from './types'
import { FormTypeEnum } from './types'

export const HIDDEN_SECRET_VALUE = '[__HIDDEN__]'

export const getInitialSchemaValues = (
  schemas: readonly FormSchema[],
  overrides?: SchemaFormValues,
): SchemaFormValues => {
  const values: SchemaFormValues = {}
  for (const schema of schemas) {
    if (schema.default !== undefined) values[schema.name] = schema.default
  }
  if (overrides) {
    for (const [key, value] of Object.entries(overrides)) {
      if (value !== undefined) values[key] = value
    }
  }
  return values
}

export const isSchemaFieldVisible = (
  schema: Pick<FormSchema, 'show_on'>,
  values: SchemaFormValues,
): boolean => {
  if (!schema.show_on?.length) return true
  return schema.show_on.every((condition) => values[condition.variable] === condition.value)
}

export const hasSchemaValue = (value: unknown, options?: { trimStrings?: boolean }): boolean => {
  if (value === undefined || value === null) return false
  if (typeof value === 'string')
    return options?.trimStrings ? value.trim().length > 0 : value.length > 0
  if (Array.isArray(value)) return value.length > 0
  return true
}

export const areRequiredSchemaFieldsFilled = (
  schemas: readonly FormSchema[],
  values: SchemaFormValues,
  options?: { trimStrings?: boolean },
): boolean => {
  return schemas.every((schema) => {
    if (!schema.required || !isSchemaFieldVisible(schema, values)) return true
    return hasSchemaValue(values[schema.name], options)
  })
}

export const maskPristineSecretValues = (
  schemas: readonly FormSchema[],
  values: SchemaFormValues,
  dirtyFields: ReadonlySet<string>,
): SchemaFormValues => {
  const result: SchemaFormValues = { ...values }
  for (const schema of schemas) {
    if (schema.type === FormTypeEnum.secretInput && !dirtyFields.has(schema.name)) {
      if (result[schema.name]) result[schema.name] = HIDDEN_SECRET_VALUE
    }
  }
  return result
}
