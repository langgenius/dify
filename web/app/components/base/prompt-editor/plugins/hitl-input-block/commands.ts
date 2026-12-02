import { createCommand } from 'lexical'

export const HITL_INPUT_NODE_TYPE = 'hitl-input-block'
export const DELETE_HITL_INPUT_BLOCK_COMMAND = createCommand<void>(
  'DELETE_HITL_INPUT_BLOCK_COMMAND',
)
