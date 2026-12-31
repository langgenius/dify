import type { TFunction } from 'i18next'
import type { NodeDefault } from '@/app/components/workflow/types'
import type {
  AgentLoopEndNodeType,
  AgentLoopNodeType,
  AgentLoopStartNodeType,
} from './types'
import { BlockClassification } from '@/app/components/workflow/block-selector/types'
import { LogicalOperator } from '@/app/components/workflow/nodes/loop/types'
import { BlockEnum } from '@/app/components/workflow/types'
import { genNodeMetaData } from '@/app/components/workflow/utils/gen-node-meta-data'

const agentLoopMeta = genNodeMetaData({
  classification: BlockClassification.Default,
  sort: 1,
  type: BlockEnum.AgentLoop,
  author: 'Dify',
  isTypeFixed: true,
})

export const agentLoopDefault: NodeDefault<AgentLoopNodeType> = {
  metaData: agentLoopMeta,
  defaultValue: {
    start_node_id: '',
    max_steps: 15,
    system_prompt: 'You are a helpful AI assistant. Use tools when needed to answer accurately.',
    tools: [],
    sandbox: {
      enabled: true,
      mode: 'ephemeral',
      idle_hibernate_seconds: 300,
      command_timeout_seconds: 60,
      requires_approval: false,
    },
    skills: [],
    persist_in_conversation: false,
    context_id: 'default',
    break_conditions: [],
    logical_operator: LogicalOperator.and,
    output_selector: null,
    cache_control_enabled: true,
    max_context_tokens: 128000,
    _children: [],
    _collapsed: false,
  },
  checkValid(payload: AgentLoopNodeType, t: TFunction<['workflow']>) {
    if (!payload.start_node_id) {
      return {
        isValid: false,
        errorMessage: t(($) => $['errorMsg.fieldRequired'], {
          ns: 'workflow',
          field: 'start_node_id',
        }),
      }
    }
    if (!payload.max_steps || payload.max_steps < 1) {
      return {
        isValid: false,
        errorMessage: t(($) => $['errorMsg.fieldRequired'], {
          ns: 'workflow',
          field: 'max_steps',
        }),
      }
    }
    return { isValid: true, errorMessage: '' }
  },
}

export const agentLoopStartDefault: NodeDefault<AgentLoopStartNodeType> = {
  metaData: genNodeMetaData({
    classification: BlockClassification.Logic,
    sort: 1,
    type: BlockEnum.AgentLoopStart,
    isStart: true,
    isUndeletable: true,
    isSingleton: true,
    isTypeFixed: true,
  }),
  defaultValue: {},
  checkValid() {
    return { isValid: true, errorMessage: '' }
  },
}

export const agentLoopEndDefault: NodeDefault<AgentLoopEndNodeType> = {
  metaData: genNodeMetaData({
    classification: BlockClassification.Logic,
    sort: 4,
    type: BlockEnum.AgentLoopEnd,
    isTypeFixed: true,
  }),
  defaultValue: {},
  checkValid() {
    return { isValid: true, errorMessage: '' }
  },
}

export default agentLoopDefault
