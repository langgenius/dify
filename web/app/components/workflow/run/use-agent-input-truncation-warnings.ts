import type { NodeTracing } from '@/types/workflow'
import { use } from 'react'
import { BlockEnum } from '../types'
import { AgentInputTruncationContext } from './agent-input-truncation-context'

type InputTextTruncation = {
  selector: [string, string, ...string[]]
  original_characters: number
  limit: number
  sent_characters: number
}

function isCharacterCount(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}

function isInputTextTruncation(value: unknown): value is InputTextTruncation {
  if (typeof value !== 'object' || value === null || !('selector' in value)) return false

  return (
    Array.isArray(value.selector) &&
    value.selector.length >= 2 &&
    value.selector.every((segment) => typeof segment === 'string' && segment.length > 0) &&
    'original_characters' in value &&
    isCharacterCount(value.original_characters) &&
    'limit' in value &&
    isCharacterCount(value.limit) &&
    'sent_characters' in value &&
    isCharacterCount(value.sent_characters)
  )
}

export function useAgentInputTruncationWarnings(
  nodeInfo: NodeTracing | undefined,
  externalInvocationId: string | undefined,
) {
  const resolveNodeTitle = use(AgentInputTruncationContext)
  if (
    !resolveNodeTitle ||
    externalInvocationId ||
    (nodeInfo?.node_type !== BlockEnum.Agent && nodeInfo?.node_type !== BlockEnum.AgentV2)
  )
    return undefined

  const agentLog = nodeInfo.execution_metadata?.agent_log
  if (
    !agentLog ||
    typeof agentLog !== 'object' ||
    Array.isArray(agentLog) ||
    !Array.isArray(agentLog.input_text_truncations)
  )
    return undefined

  const warnings = agentLog.input_text_truncations.filter(isInputTextTruncation)
  return warnings.length ? { warnings, resolveNodeTitle } : undefined
}
