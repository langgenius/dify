import type { CommonNodeType, ValueSelector } from '@/app/components/workflow/types'
import type { Condition, LogicalOperator } from '@/app/components/workflow/nodes/loop/types'

export type AgentToolProviderType = 'builtin' | 'plugin' | 'api' | 'mcp' | 'workflow' | 'sandbox'

export type SandboxLifecycleMode = 'ephemeral' | 'persistent'

export type AgentSandboxConfig = {
  enabled: boolean
  mode: SandboxLifecycleMode
  idle_hibernate_seconds: number
  command_timeout_seconds: number
  requires_approval: boolean
}

export type AgentSkillRef = {
  skill_id: string
  name: string
  display_name?: string
  description?: string
  version_id?: string | null
}

export type AgentToolBinding = {
  id: string
  name: string
  description: string
  provider_type: AgentToolProviderType
  provider_id: string
  tool_name: string
  llm_parameters: {
    type: 'object'
    properties: Record<string, { type: string; description?: string }>
    required: string[]
  }
  bound_parameters: Record<string, unknown>
  requires_approval: boolean
  max_calls_per_run?: number
  max_output_chars?: number
}

export type AgentLoopNodeType = CommonNodeType & {
  start_node_id: string
  max_steps: number
  system_prompt: string
  tools: AgentToolBinding[]
  sandbox?: AgentSandboxConfig
  skills?: AgentSkillRef[]
  persist_in_conversation: boolean
  context_id: string
  break_conditions: Condition[]
  logical_operator: LogicalOperator
  output_selector?: ValueSelector | null
  cache_control_enabled: boolean
  max_context_tokens: number
  _collapsed?: boolean
}

export type AgentLoopStartNodeType = CommonNodeType

export type AgentLoopEndNodeType = CommonNodeType
