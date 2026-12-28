import type { Field } from '@/app/components/workflow/nodes/llm/types'
import type { NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { matchNotSystemVars } from '@/app/components/workflow/nodes/_base/components/variable/node-used-vars'
import { isSpecialVar } from '@/app/components/workflow/nodes/_base/components/variable/var-prefix'
import { Type } from '@/app/components/workflow/nodes/llm/types'
import { VarType } from '@/app/components/workflow/types'
import { normalizeMime } from '../mime-type'

export function isExternalAgentTaskVariableSupported(
  inputModes: readonly string[],
  variable: Pick<Var, 'type'>,
  fileModes: readonly string[],
) {
  const supports = (value: string) => {
    const mime = normalizeMime(value)
    return inputModes.some((mode) => {
      const normalized = normalizeMime(mode)
      return normalized === mime || normalized === `${mime.split('/')[0]}/*` || normalized === '*/*'
    })
  }
  if (variable.type === VarType.string) return supports('text/plain')
  if (variable.type === VarType.file || variable.type === VarType.arrayFile)
    return fileModes.some(supports)
  return false
}

function getSchemaFieldType(field: Field): VarType {
  switch (field.type) {
    case Type.number:
      return VarType.number
    case Type.boolean:
      return VarType.boolean
    case Type.object:
      return VarType.object
    case Type.file:
      return VarType.file
    case Type.array:
      switch (field.items?.type) {
        case Type.string:
          return VarType.arrayString
        case Type.number:
          return VarType.arrayNumber
        case Type.boolean:
          return VarType.arrayBoolean
        case Type.object:
          return VarType.arrayObject
        case Type.file:
          return VarType.arrayFile
        default:
          return VarType.array
      }
    case Type.arrayString:
      return VarType.arrayString
    case Type.arrayNumber:
      return VarType.arrayNumber
    case Type.arrayObject:
      return VarType.arrayObject
    default:
      return VarType.string
  }
}

export function filterExternalAgentTaskVariables(
  availableVars: NodeOutPutVar[],
  supports: (variable: Pick<Var, 'type'>) => boolean,
): NodeOutPutVar[] {
  function filterProperties(fields: Record<string, Field>): Record<string, Field> {
    return Object.fromEntries(
      Object.entries(fields).flatMap(([name, field]) => {
        if (supports({ type: getSchemaFieldType(field) })) return [[name, field]]
        if (!field.properties) return []
        const properties = filterProperties(field.properties)
        return Object.keys(properties).length ? [[name, { ...field, properties }]] : []
      }),
    )
  }

  function filterVariables(variables: Var[]): Var[] {
    return variables.flatMap((variable) => {
      if (!variable.children) return supports(variable) ? [variable] : []
      if (Array.isArray(variable.children)) {
        const children = filterVariables(variable.children)
        return children.length || supports(variable) ? [{ ...variable, children }] : []
      }
      const properties = filterProperties(variable.children.schema.properties)
      if (!Object.keys(properties).length) return []
      const children = {
        ...variable.children,
        schema: { ...variable.children.schema, properties },
      }
      return [{ ...variable, children }]
    })
  }

  return availableVars.flatMap((group) => {
    const vars = filterVariables(group.vars)
    return vars.length ? [{ ...group, vars }] : []
  })
}

function findVariable(variables: Var[], path: string[]): Var | undefined {
  // Prefer the longest name because special variables can be stored as env.KEY or sys.query.
  for (let length = path.length; length > 0; length--) {
    const variable = variables.find((item) => item.variable === path.slice(0, length).join('.'))
    if (!variable) continue
    if (length === path.length) return variable
    const remaining = path.slice(length)
    if (Array.isArray(variable.children)) return findVariable(variable.children, remaining)
    if (!variable.children) continue

    let properties: Record<string, Field> | undefined = variable.children.schema.properties
    let field: Field | undefined
    for (const key of remaining) {
      field = properties?.[key]
      if (!field) break
      properties = field.properties
    }
    if (field) return { variable: remaining.join('.'), type: getSchemaFieldType(field) }
  }
  return undefined
}

export function resolveExternalAgentTaskVariable(
  selector: ValueSelector,
  availableVars: NodeOutPutVar[],
): Var | undefined {
  const [nodeId, ...path] = selector
  const group = availableVars.find((item) => item.nodeId === nodeId)
  if (group) {
    const variable = findVariable(group.vars, path) ?? findVariable(group.vars, selector)
    if (variable) return variable
  }
  // System, environment, conversation and RAG fields are often flattened into their group.
  if (!isSpecialVar(nodeId ?? '')) return undefined
  for (const item of availableVars) {
    const variable = findVariable(item.vars, selector)
    if (variable) return variable
  }
  return undefined
}

export function getExternalAgentTaskVariableIssues(
  inputModes: readonly string[],
  task: string,
  availableVars: NodeOutPutVar[],
  fileModes: readonly string[],
) {
  return matchNotSystemVars([task]).flatMap((selector) => {
    const variable = resolveExternalAgentTaskVariable(selector, availableVars)
    // Missing references keep the existing invalid-reference diagnostic, rather than guessing a type.
    if (!variable || isExternalAgentTaskVariableSupported(inputModes, variable, fileModes))
      return []
    return [{ selector, variable: selector.slice(1).join('.'), type: variable.type }]
  })
}
