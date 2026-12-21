import type {
  DeclaredOutputConfig,
  DeclaredOutputType,
  WorkflowOutputRoutes,
} from '@dify/contracts/api/console/apps/types.gen'
import type { AgentV2NodeType } from './types'
import type { Var } from '@/app/components/workflow/types'
import { VarType } from '@/app/components/workflow/types'

export const agentV2SystemTextOutput: DeclaredOutputConfig = Object.freeze({
  name: 'text',
  type: 'string',
  required: false,
  description: 'Free-form text answer.',
})

export const AGENT_V2_RESERVED_OUTPUT_NAMES: ReadonlySet<string> = new Set([
  'text',
  'switch',
  '_session',
])

const outputVarTypes: Record<DeclaredOutputType, VarType> = {
  array: VarType.array,
  boolean: VarType.boolean,
  file: VarType.file,
  number: VarType.number,
  object: VarType.object,
  string: VarType.string,
}

const arrayItemVarTypes: Record<DeclaredOutputType, VarType> = {
  array: VarType.array,
  boolean: VarType.arrayBoolean,
  file: VarType.arrayFile,
  number: VarType.arrayNumber,
  object: VarType.arrayObject,
  string: VarType.arrayString,
}

type DeclaredOutputNode = {
  name: string
  type: DeclaredOutputType
  array_item?: {
    type?: DeclaredOutputType | null
    children?: readonly unknown[] | null
  } | null
  children?: readonly unknown[] | null
}

const isDeclaredOutputType = (value: unknown): value is DeclaredOutputType =>
  typeof value === 'string' && value in outputVarTypes

const isDeclaredOutputNode = (value: unknown): value is DeclaredOutputNode => {
  if (!value || typeof value !== 'object') return false

  const node = value as { name?: unknown; type?: unknown }
  return typeof node.name === 'string' && isDeclaredOutputType(node.type)
}

const readDeclaredOutputChildren = (output: DeclaredOutputNode): DeclaredOutputNode[] => {
  const isArrayObject =
    output.type === 'array' && (!output.array_item?.type || output.array_item.type === 'object')
  const rawChildren = isArrayObject
    ? output.array_item?.children
    : output.type === 'object'
      ? output.children
      : undefined

  if (!Array.isArray(rawChildren)) return []

  return rawChildren.filter(isDeclaredOutputNode)
}

const declaredOutputToVar = (output: DeclaredOutputNode): Var => {
  const children = readDeclaredOutputChildren(output).map(declaredOutputToVar)
  const variable: Var = {
    variable: output.name,
    type: getDeclaredOutputVarType(output),
  }

  if (children.length) variable.children = children

  return variable
}

export function getAgentV2DeclaredOutputs(data: AgentV2NodeType) {
  return normalizeAgentV2DeclaredOutputs(
    data.agent_declared_outputs ?? [],
    data.agent_output_routes,
  )
}

export function getAgentV2CustomDeclaredOutputs(outputs: readonly DeclaredOutputConfig[]) {
  return outputs.filter((output) => !AGENT_V2_RESERVED_OUTPUT_NAMES.has(output.name))
}

export function normalizeAgentV2DeclaredOutputs(
  outputs: readonly DeclaredOutputConfig[],
  routes?: WorkflowOutputRoutes,
) {
  const systemOutputs: DeclaredOutputConfig[] = [agentV2SystemTextOutput]
  if (routes?.enabled)
    systemOutputs.push({
      name: 'switch',
      type: 'string',
      required: true,
      description: 'Selected output route ID.',
    })
  return [...systemOutputs, ...getAgentV2CustomDeclaredOutputs(outputs)]
}

export function getDeclaredOutputVarType(output: Pick<DeclaredOutputNode, 'type' | 'array_item'>) {
  if (output.type === 'array') {
    const itemType = output.array_item?.type
    return itemType ? arrayItemVarTypes[itemType] : VarType.arrayObject
  }

  return outputVarTypes[output.type]
}

export function declaredOutputsToVars(outputs: readonly DeclaredOutputConfig[]): Var[] {
  return outputs.map((output) => declaredOutputToVar(output))
}

export function getAgentV2OutputVars(data: AgentV2NodeType): Var[] {
  return declaredOutputsToVars(getAgentV2DeclaredOutputs(data))
}
