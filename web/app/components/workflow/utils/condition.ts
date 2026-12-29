import type { ValueSelector } from '../types'
import { VarType } from '../types'

type SavedCondition = {
  id?: string
  key?: string
  varType?: VarType
  value?: unknown
  comparison_operator?: string
  variable_selector?: ValueSelector
  sub_variable_condition?: { conditions?: SavedCondition[] }
}

const LIST_OPERATORS = new Set<string | undefined>(['contains', 'not contains'])

/** The editor finds a list item by its id. The same item gets the same id on every load. */
export const fillItemIds = (items: { id?: string }[] = [], prefix: string) => {
  const used = new Set(items.map((item) => item.id))
  items.forEach((item, index) => {
    if (item.id) return
    let id = `${prefix}-${index}`
    while (used.has(id)) id = `${id}-${index}`
    used.add(id)
    item.id = id
  })
}

const knownType = ({ key, value, comparison_operator }: SavedCondition) => {
  if (key) return key === 'size' ? VarType.number : VarType.string
  if (typeof value !== 'boolean') return undefined
  return LIST_OPERATORS.has(comparison_operator) ? VarType.arrayBoolean : VarType.boolean
}

/** Adds what only the editor stores with a condition, for a graph that was written without it. */
export const fillConditions = (conditions: SavedCondition[] = []) => {
  fillItemIds(conditions, 'condition')
  conditions.forEach((condition) => {
    const type = condition.varType ?? knownType(condition)
    if (type) condition.varType = type
    if (condition.sub_variable_condition) {
      condition.sub_variable_condition.conditions ??= []
      fillConditions(condition.sub_variable_condition.conditions)
    }
  })
}

/** `conditions`, each with the type of the variable it reads when none is stored. */
export const withVariableTypes = <T extends SavedCondition>(
  conditions: T[],
  getVariableType: (selector: ValueSelector) => VarType,
): T[] =>
  conditions.map((condition) =>
    condition.varType || !condition.variable_selector?.length
      ? condition
      : { ...condition, varType: getVariableType(condition.variable_selector) },
  )
