import type { ToolFormSchema } from './to-form-schema'
import type { ResourceVarInputs } from '@/app/components/workflow/nodes/_base/types'
import equal from 'fast-deep-equal'
import { isToolSettingShowOnSatisfied } from '@/app/components/plugins/plugin-detail-panel/tool-selector/utils/show-on'
import { resetToolSettingFieldValue } from './to-form-schema'

type ToolConfig<T> = {
  settings: ResourceVarInputs
  parameters: Record<string, T>
}

type ParameterRules<T> = {
  isVisible: (conditions: ToolFormSchema['show_on'], values: Record<string, T>) => boolean
  reset: (schema: ToolFormSchema, previous?: T) => T
}

function changedKeys<T>(previous: Record<string, T>, next: Record<string, T>) {
  if (previous === next) return []
  const keys = new Set([...Object.keys(previous), ...Object.keys(next)])
  return [...keys].filter((key) => !equal(previous[key], next[key]))
}

// Visibility is local to a form. Reset dependencies span the whole configuration.
export function applyToolConfigChange<T>(
  schemas: ToolFormSchema[],
  previous: ToolConfig<T>,
  change: Partial<ToolConfig<T>>,
  parameterRules: ParameterRules<T>,
): ToolConfig<T> {
  const next = { ...previous, ...change }
  if (!schemas.some((schema) => schema.reset_on_change.length || schema.show_on.length)) return next

  const changed = new Set([
    ...changedKeys(previous.settings, next.settings),
    ...changedKeys(previous.parameters, next.parameters),
  ])
  const isVisible = (schema: ToolFormSchema, config: ToolConfig<T>) =>
    schema.form === 'llm'
      ? parameterRules.isVisible(schema.show_on, config.parameters)
      : isToolSettingShowOnSatisfied(schema.show_on, config.settings)

  // Each round reads one snapshot. A field already edited or reset cannot be
  // overwritten by a later dependency, even when a visibility change closes a cycle.
  while (changed.size) {
    const pending = schemas.filter(
      (schema) =>
        !changed.has(schema.variable) &&
        (schema.reset_on_change.some((key) => changed.has(key)) ||
          (schema.show_on.length && isVisible(schema, previous) && !isVisible(schema, next))),
    )
    const before = changed.size
    for (const schema of pending) {
      const key = schema.variable
      if (schema.form === 'llm') {
        const reset = parameterRules.reset(schema, previous.parameters[key])
        if (equal(reset, next.parameters[key])) continue
        next.parameters = { ...next.parameters, [key]: reset }
      } else {
        const reset = resetToolSettingFieldValue(schema)
        if (equal(reset, next.settings[key])) continue
        next.settings = { ...next.settings, [key]: reset }
      }
      changed.add(key)
    }
    if (changed.size === before) break
  }
  return next
}
