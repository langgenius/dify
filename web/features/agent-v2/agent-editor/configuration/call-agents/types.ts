import type {
  AgentCallCandidateRef,
  CallTargetIdentity,
} from '@dify/contracts/api/console/agent/types.gen'

export type AgentCallConfiguration = {
  candidates: readonly AgentCallCandidateRef[]
  canReadReferences: boolean
  onAdd?: (target: CallTargetIdentity) => Promise<unknown>
  onRemove?: (target: AgentCallCandidateRef) => Promise<unknown>
}
