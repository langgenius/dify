import type { CommonNodeType, ValueSelector } from '@/app/components/workflow/types'
import type { AgentToolBinding } from '../agent-loop/types'

export type IntentExecutionMode = 'execute' | 'reject_all'
export type IntentErrorPolicy = 'return_to_model' | 'fail_node'

export type IntentExecutorNodeType = CommonNodeType & {
  tool_calls_selector?: ValueSelector | null
  use_enclosing_toolset: boolean
  tools: AgentToolBinding[]
  execution_mode: IntentExecutionMode
  decisions_selector?: ValueSelector | null
  rejection_reason_template: string
  error_policy: IntentErrorPolicy
  max_output_chars: number
  auto_append_context: boolean
}
