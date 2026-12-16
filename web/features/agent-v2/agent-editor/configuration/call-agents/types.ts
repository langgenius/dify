import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
} from '@dify/contracts/api/console/agent/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'

export type CallAgentDetailsTarget = CallTargetIdentity & {
  icon?: AppIconProps['icon']
  role?: string | null
}

export type AgentCallConfiguration = {
  candidates: readonly AgentCallCandidateRef[]
  canReadReferences: boolean
  allowTemporaryAgents?: boolean
  onAdd?: (target: CallTargetIdentity) => Promise<unknown>
  onRemove?: (target: AgentCallCandidateRef) => Promise<unknown>
  onReplace?: (previous: AgentCallCandidateRef, target: CallTargetIdentity) => Promise<unknown>
  onSetAllowTemporaryAgents?: (enabled: boolean) => Promise<boolean>
}
