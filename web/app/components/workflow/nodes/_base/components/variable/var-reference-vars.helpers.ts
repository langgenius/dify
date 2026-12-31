import type { Field, StructuredOutput } from '@/app/components/workflow/nodes/llm/types'
import type { NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { VAR_SHOW_NAME_MAP } from '@/app/components/workflow/constants'
import { Type } from '@/app/components/workflow/nodes/llm/types'
import { VarType } from '@/app/components/workflow/types'
import { checkKeys } from '@/utils/var'
import { isSpecialVar } from './var-prefix'
import { structFieldToVarType, varTypeToStructType } from './var-type'

export const getVariableDisplayName = (
  variable: string,
  isFlat: boolean,
  isInCodeGeneratorInstructionEditor?: boolean,
) => {
  if (VAR_SHOW_NAME_MAP[variable]) return VAR_SHOW_NAME_MAP[variable]
  if (!isFlat) return variable
  if (variable === 'current')
    return isInCodeGeneratorInstructionEditor ? 'current_code' : 'current_prompt'
  return variable
}

export const getVariableCategory = ({
  isEnv,
  isChatVar,
  isLoopVar,
  isRagVariable,
}: {
  isEnv: boolean
  isChatVar: boolean
  isLoopVar?: boolean
  isRagVariable?: boolean
}) => {
  if (isEnv) return 'environment'
  if (isChatVar) return 'conversation'
  if (isLoopVar) return 'loop'
  if (isRagVariable) return 'rag'
  return 'system'
}

export const normalizeSpecialVariableSelector = (selector: ValueSelector): ValueSelector => {
  const scopedVariable = selector[1]?.split('.')
  if (scopedVariable && scopedVariable.length > 1 && isSpecialVar(scopedVariable[0]!))
    return [...scopedVariable, ...selector.slice(2)]

  return selector
}

export const getValueSelector = ({
  itemData,
  isFlat,
  isSupportFileVar,
  isFile,
  isSys,
  isEnv,
  isChatVar,
  isRagVariable,
  nodeId,
  objPath,
  filterVar,
}: {
  itemData: Var
  isFlat?: boolean
  isSupportFileVar?: boolean
  isFile: boolean
  isSys: boolean
  isEnv: boolean
  isChatVar: boolean
  isRagVariable?: boolean
  nodeId: string
  objPath: string[]
  filterVar?: (payload: Var, selector: ValueSelector) => boolean
}): ValueSelector | undefined => {
  if (!isSupportFileVar && isFile) return undefined

  const selector = isFlat
    ? [itemData.variable]
    : isSys || isEnv || isChatVar || isRagVariable
      ? [...objPath, ...itemData.variable.split('.')]
      : [nodeId, ...objPath, itemData.variable]
  return !filterVar || filterVar(itemData, selector) ? selector : undefined
}

const getVisibleChildren = (vars: Var[]) => {
  return vars.filter(
    (variable) =>
      checkKeys([variable.variable], false).isValid ||
      isSpecialVar(variable.variable.split('.')[0]!),
  )
}

const includesSearchText = (value: string | undefined, searchTextLower: string) => {
  if (!value) return false

  return value.toLowerCase().includes(searchTextLower)
}

const isStructuredOutputChildren = (children: Var['children']): children is StructuredOutput => {
  return !!children && !Array.isArray(children) && 'schema' in children
}

function varsToStructProperties(children: Var[]): Record<string, Field> {
  const properties: Record<string, Field> = {}
  for (const child of children) properties[child.variable] = varToStructField(child)

  return properties
}

function varToStructField(variable: Var): Field {
  const field: Field = {
    type: varTypeToStructType(variable.type),
  }

  if (Array.isArray(variable.children) && variable.children.length > 0) {
    if (variable.type === VarType.object)
      field.properties = varsToStructProperties(variable.children)
    else if (variable.type === VarType.arrayObject) {
      field.items = {
        type: Type.object,
        properties: varsToStructProperties(variable.children),
      }
    }
  }

  return field
}

export const objectChildrenToStructuredOutput = (children: Var[]): StructuredOutput => ({
  schema: {
    type: Type.object,
    properties: varsToStructProperties(children),
    required: [],
    additionalProperties: false,
  },
})

const findStructFieldByPath = (
  structuredOutput: StructuredOutput,
  path: string[],
): Field | undefined => {
  let currentProperties: Record<string, Field> | undefined = structuredOutput.schema.properties
  let currentField: Field | undefined

  for (const segment of path) {
    currentField = currentProperties?.[segment]
    if (!currentField) return undefined
    currentProperties = currentField.properties
  }

  return currentField
}

const buildVarFromStructField = (variable: string, field: Field): Var => {
  const type = structFieldToVarType(field)
  const childVar: Var = {
    variable,
    type,
  }
  if (field.description !== undefined) childVar.des = field.description
  if (field.schemaType !== undefined) childVar.schemaType = field.schemaType
  if (type === VarType.object && field.properties) {
    childVar.children = {
      schema: {
        type: Type.object,
        properties: field.properties,
        required: field.required,
        additionalProperties: false,
      },
    }
  }
  return childVar
}

export const resolveSelectedChildVar = (
  parentVar: Var,
  valueSelector: ValueSelector,
  field?: Field,
): Var => {
  const childPath = valueSelector.slice(2)
  if (childPath.length === 0) return parentVar

  if (Array.isArray(parentVar.children)) {
    let currentChildren: Var['children'] = parentVar.children
    let matchedVar: Var | undefined

    for (const segment of childPath) {
      if (Array.isArray(currentChildren)) {
        matchedVar = currentChildren.find((child) => child.variable === segment)
        if (!matchedVar) break
        currentChildren = matchedVar.children
      } else if (isStructuredOutputChildren(currentChildren)) {
        const nestedField = currentChildren.schema.properties[segment]
        if (!nestedField) {
          matchedVar = undefined
          break
        }
        matchedVar = buildVarFromStructField(segment, nestedField)
        currentChildren = matchedVar.children
      } else {
        matchedVar = undefined
        break
      }
    }

    if (matchedVar) return matchedVar
  }

  const resolvedField =
    field ??
    (isStructuredOutputChildren(parentVar.children)
      ? findStructFieldByPath(parentVar.children, childPath)
      : undefined)

  if (resolvedField) return buildVarFromStructField(childPath[childPath.length - 1]!, resolvedField)

  return parentVar
}

const matchesStructuredField = (
  fieldName: string,
  field: Field,
  searchTextLower: string,
): boolean => {
  if (includesSearchText(fieldName, searchTextLower)) return true

  if (field.properties)
    return Object.entries(field.properties).some(([childName, childField]) =>
      matchesStructuredField(childName, childField, searchTextLower),
    )

  if (field.items) return matchesStructuredField(field.items.type, field.items, searchTextLower)

  return false
}

const matchesVariableSearch = (variable: Var, searchTextLower: string): boolean => {
  if (
    includesSearchText(variable.variable, searchTextLower) ||
    includesSearchText(variable.des, searchTextLower) ||
    includesSearchText(variable.schemaType, searchTextLower)
  ) {
    return true
  }

  if (!variable.children) return false

  if (Array.isArray(variable.children))
    return getVisibleChildren(variable.children).some((child) =>
      matchesVariableSearch(child, searchTextLower),
    )

  if (isStructuredOutputChildren(variable.children))
    return Object.entries(variable.children.schema.properties).some(([fieldName, field]) =>
      matchesStructuredField(fieldName, field, searchTextLower),
    )

  return false
}

export const filterReferenceVars = (vars: NodeOutPutVar[], searchText: string) => {
  const searchTextLower = searchText.toLowerCase()

  return vars
    .map((node) => ({ ...node, vars: getVisibleChildren(node.vars) }))
    .filter((node) => node.vars.length > 0)
    .filter((node) => {
      if (!searchText) return true
      return (
        node.vars.some((variable) => matchesVariableSearch(variable, searchTextLower)) ||
        node.title.toLowerCase().includes(searchTextLower)
      )
    })
    .map((node) => {
      if (!searchText || node.title.toLowerCase().includes(searchTextLower)) return node

      return {
        ...node,
        vars: node.vars.filter((variable) => matchesVariableSearch(variable, searchTextLower)),
      }
    })
}

const NESTED_VARIABLE_TYPES: readonly VarType[] = [VarType.object, VarType.file]

const hasStructuredOutputChildren = (itemData: Var): boolean =>
  itemData.type === VarType.object &&
  Boolean((itemData.children as StructuredOutput)?.schema?.properties)

const hasNestedVarChildren = (itemData: Var): boolean =>
  NESTED_VARIABLE_TYPES.includes(itemData.type) &&
  Array.isArray(itemData.children) &&
  itemData.children.length > 0

export const getVariableStructuredOutput = (itemData: Var): StructuredOutput | null => {
  if (hasStructuredOutputChildren(itemData)) return itemData.children as StructuredOutput
  if (!hasNestedVarChildren(itemData)) return null

  return objectChildrenToStructuredOutput(itemData.children as Var[])
}

export const resolveVariableValueSelector = ({
  itemData,
  isFlat,
  isSupportFileVar,
  nodeId,
  objPath,
  filterVar,
}: {
  itemData: Var
  isFlat?: boolean
  isSupportFileVar?: boolean
  nodeId: string
  objPath: string[]
  filterVar?: (payload: Var, selector: ValueSelector) => boolean
}): ValueSelector | undefined => {
  const isStructureOutput = hasStructuredOutputChildren(itemData)
  const isFile = itemData.type === VarType.file && !isStructureOutput
  const isSys = itemData.variable.startsWith('sys.')
  const isEnv = itemData.variable.startsWith('env.')
  const isChatVar = itemData.variable.startsWith('conversation.')
  const isRagVariable = itemData.isRagVariable

  return getValueSelector({
    itemData,
    isFlat,
    isSupportFileVar,
    isFile,
    isSys,
    isEnv,
    isChatVar,
    isRagVariable,
    nodeId,
    objPath,
    filterVar,
  })
}

export type FlattenedStructuredField = {
  key: string
  name: string
  valueSelector: ValueSelector
  field: Field
}

const MAX_STRUCTURED_FIELD_DEPTH = 10

export const flattenStructuredFields = (
  rootSelector: ValueSelector,
  payload: StructuredOutput,
): FlattenedStructuredField[] => {
  const result: FlattenedStructuredField[] = []

  const visit = (properties: Record<string, Field>, prefix: ValueSelector, depth: number) => {
    if (depth > MAX_STRUCTURED_FIELD_DEPTH) return
    for (const [name, field] of Object.entries(properties)) {
      const valueSelector = [...prefix, name]
      result.push({
        key: valueSelector.join('.'),
        name,
        valueSelector,
        field,
      })
      if (depth < MAX_STRUCTURED_FIELD_DEPTH && field.type === Type.object && field.properties)
        visit(field.properties, valueSelector, depth + 1)
    }
  }

  visit(payload.schema.properties, rootSelector, 1)
  return result
}
