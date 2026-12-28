import type { DeclaredOutputConfig } from '@dify/contracts/api/console/apps/types.gen'
import type { ExternalAgentOverview } from '../model'
import type { ExternalAgentWorkflowPreviewNodeData } from './types'
import type { NodeOutPutVar } from '@/app/components/workflow/types'
import { matchNotSystemVars } from '@/app/components/workflow/nodes/_base/components/variable/node-used-vars'
import { VarType } from '@/app/components/workflow/types'
import { isNotFoundError } from '@/service/http-error'
import { asRecord } from '../model'
import { getExternalAgentDeclaredOutputs } from './defaults'
import {
  getExternalAgentTaskVariableIssues,
  isExternalAgentTaskVariableSupported,
  resolveExternalAgentTaskVariable,
} from './task-variables'

export function containsExternalFileOutput(value: unknown): boolean {
  const output = asRecord(value)
  return (
    output.type === 'file' ||
    (Array.isArray(output.children) && output.children.some(containsExternalFileOutput)) ||
    (!!output.array_item && containsExternalFileOutput(output.array_item))
  )
}

function getOutputDefault(output: Record<string, unknown>) {
  const strategy = asRecord(output.failure_strategy)
  if (strategy.on_failure === 'default_value') return { value: strategy.default_value }
  if (Object.hasOwn(output, 'default_value')) return { value: output.default_value }
}

function isJsonValue(value: unknown): boolean {
  if (typeof value === 'number') return Number.isFinite(value)
  if (Array.isArray(value)) return value.every(isJsonValue)
  if (value && typeof value === 'object') return Object.values(value).every(isJsonValue)
  return value === null || typeof value === 'string' || typeof value === 'boolean'
}

function matchesExternalOutputType(value: unknown, declaration: unknown): boolean {
  const output = asRecord(declaration)
  switch (output.type) {
    case 'string':
      return typeof value === 'string'
    case 'boolean':
      return typeof value === 'boolean'
    case 'number':
      return typeof value === 'number' && Number.isFinite(value)
    case 'array':
      return (
        !!output.array_item &&
        Array.isArray(value) &&
        value.every((item) => matchesExternalOutputType(item, output.array_item))
      )
    case 'object': {
      if (!value || typeof value !== 'object' || Array.isArray(value)) return false
      if (!Array.isArray(output.children) || !output.children.length) return isJsonValue(value)
      const values = asRecord(value)
      return output.children.every((declaration) => {
        const child = asRecord(declaration)
        if (typeof child.name !== 'string') return false
        const provided = Object.hasOwn(values, child.name)
        if (!provided && child.required === false) return true
        if (provided && matchesExternalOutputType(values[child.name], child)) return true
        const fallback = getOutputDefault(child)
        return !!fallback && matchesExternalOutputType(fallback.value, child)
      })
    }
    default:
      return false
  }
}

export function isExternalOutputDefaultValid(declaration: unknown): boolean {
  const output = asRecord(declaration)
  const fallback = getOutputDefault(output)
  return (
    !fallback ||
    (!containsExternalFileOutput(output) && matchesExternalOutputType(fallback.value, output))
  )
}

function isSupportedOutput(value: unknown): boolean {
  const output = asRecord(value)
  const strategy = asRecord(output.failure_strategy)
  if (asRecord(strategy.retry).enabled === true || asRecord(output.check).enabled === true)
    return false
  if (
    Object.values(asRecord(output.file)).some((value) =>
      Array.isArray(value) ? value.length > 0 : Boolean(value),
    )
  )
    return false
  if (
    strategy.on_failure !== undefined &&
    strategy.on_failure !== 'stop' &&
    strategy.on_failure !== 'default_value'
  )
    return false
  if (asRecord(output.array_item).type === 'array') return false
  if (!isExternalOutputDefaultValid(output)) return false
  if (Array.isArray(output.children) && !output.children.every(isSupportedOutput)) return false
  return !output.array_item || isSupportedOutput(output.array_item)
}

export function hasUnsupportedExternalOutputs(outputs: DeclaredOutputConfig[] = []) {
  return outputs.some((output) => !isSupportedOutput(output))
}

export function getExternalAgentNodeIssues(
  data: ExternalAgentWorkflowPreviewNodeData,
  agentOverview: ExternalAgentOverview | undefined,
  enabled: boolean | undefined,
  availableVars: NodeOutPutVar[],
  fileModes: readonly string[] | undefined,
  detailError?: unknown,
) {
  const issues: (
    | 'unconnected'
    | 'taskRequired'
    | 'taskInputUnsupported'
    | 'disabled'
    | 'unavailable'
    | 'detailUnavailable'
    | 'outputUnsupported'
    | 'invalidVariable'
  )[] = []
  const isMissing = isNotFoundError(detailError)
  const overview = isMissing ? undefined : agentOverview
  if (!data.agent_binding?.agent_id || !data.agent_binding.binding_epoch || isMissing)
    issues.push('unconnected')
  if (!data.agent_task?.trim()) issues.push('taskRequired')
  if (enabled === false) issues.push('unavailable')
  if (data.agent_binding?.agent_id && detailError && !isMissing && !overview)
    issues.push('detailUnavailable')
  if (overview && !overview.asset.enabled) issues.push('disabled')
  if (
    overview &&
    !isExternalAgentTaskVariableSupported(overview.inputModes, { type: VarType.string }, [])
  )
    issues.push('taskInputUnsupported')
  if (
    matchNotSystemVars([data.agent_task ?? '']).some(
      (selector) => !resolveExternalAgentTaskVariable(selector, availableVars),
    )
  )
    issues.push('invalidVariable')
  if (
    hasUnsupportedExternalOutputs(data.agent_declared_outputs) ||
    data.retry_config?.retry_enabled ||
    data.default_value?.some((value) => {
      const output = getExternalAgentDeclaredOutputs(data.agent_declared_outputs).find(
        (output) => output.name === value.key,
      )
      return !output || containsExternalFileOutput(output)
    })
  )
    issues.push('outputUnsupported')
  return {
    issues,
    variableIssues:
      overview && fileModes
        ? getExternalAgentTaskVariableIssues(
            overview.inputModes,
            data.agent_task ?? '',
            availableVars,
            fileModes,
          )
        : [],
  }
}
