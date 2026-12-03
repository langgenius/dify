import type { HITLNodeProps } from './node'
import { createCommand } from 'lexical'

type InsertHITLInputBlockPayload = Pick<
  HITLNodeProps,
  | 'variableName'
  | 'nodeId'
  | 'formInputs'
  | 'onFormInputsChange'
  | 'onFormInputItemRename'
  | 'onFormInputItemRemove'
>

export const HITL_INPUT_NODE_TYPE = 'hitl-input-block'
export const INSERT_HITL_INPUT_BLOCK_COMMAND = createCommand<InsertHITLInputBlockPayload>(
  'INSERT_HITL_INPUT_BLOCK_COMMAND',
)
export const DELETE_HITL_INPUT_BLOCK_COMMAND = createCommand<void>(
  'DELETE_HITL_INPUT_BLOCK_COMMAND',
)
