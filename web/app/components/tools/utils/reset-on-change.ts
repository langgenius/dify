import type { ToolFormSchema } from './to-form-schema'
import equal from 'fast-deep-equal'

type ResettableSchema = {
  variable: string
  reset_on_change?: string[]
}

type ApplyResetOnChangeOptions<
  Schema extends ResettableSchema,
  Value extends Record<string, unknown>,
> = {
  schemas: Schema[]
  previousValue: Value
  nextValue: Value
  getResetValue: (schema: Schema) => unknown
}

const getChangedVariables = (
  previousValue: Record<string, unknown>,
  nextValue: Record<string, unknown>,
) => {
  const variables = new Set([...Object.keys(previousValue), ...Object.keys(nextValue)])
  return new Set(
    [...variables].filter((variable) => !equal(previousValue[variable], nextValue[variable])),
  )
}

export const applyResetOnChange = <
  Schema extends ResettableSchema,
  Value extends Record<string, unknown>,
>({
  schemas,
  previousValue,
  nextValue,
  getResetValue,
}: ApplyResetOnChangeOptions<Schema, Value>): Value => {
  const changedVariables = getChangedVariables(previousValue, nextValue)
  if (!changedVariables.size) return nextValue

  const directlyChangedVariables = new Set(changedVariables)
  const resetVariables = new Set<string>()
  let result: Record<string, unknown> = nextValue
  let hasPendingDependencies = true

  while (hasPendingDependencies) {
    hasPendingDependencies = false

    schemas.forEach((schema) => {
      const resetOnChange = schema.reset_on_change ?? []
      if (
        !resetOnChange.length ||
        directlyChangedVariables.has(schema.variable) ||
        resetVariables.has(schema.variable) ||
        !resetOnChange.some((variable) => changedVariables.has(variable))
      )
        return

      resetVariables.add(schema.variable)
      const resetValue = getResetValue(schema)
      if (equal(result[schema.variable], resetValue)) return

      if (result === nextValue) result = { ...nextValue }
      result[schema.variable] = resetValue
      changedVariables.add(schema.variable)
      hasPendingDependencies = true
    })
  }

  return result as Value
}

type ToolConfig<T> = {
  settings: Record<string, T>
  parameters: Record<string, T>
}

// Dependencies can cross sections in either direction. Resolve the whole graph once,
// then update only the entries that reset, preserving the other section when untouched.
export function applyToolConfigChange<T>(
  schemas: ToolFormSchema[],
  previous: ToolConfig<T>,
  change: Partial<ToolConfig<T>>,
  getResetValue: (schema: ToolFormSchema) => T,
): ToolConfig<T> {
  const next = { ...previous, ...change }
  if (!schemas.some((schema) => schema.reset_on_change.length)) return next

  const nextValue = { ...next.settings, ...next.parameters }
  const result = applyResetOnChange({
    schemas,
    previousValue: { ...previous.settings, ...previous.parameters },
    nextValue,
    getResetValue,
  })
  if (result === nextValue) return next

  const updated: Partial<ToolConfig<T>> = {}
  for (const { variable, form } of schemas) {
    if (result[variable] === nextValue[variable]) continue
    const section = form === 'llm' ? 'parameters' : 'settings'
    const entries = (updated[section] ??= { ...next[section] })
    entries[variable] = result[variable]!
  }
  return { ...next, ...updated }
}
