import { createCommand } from 'lexical'

export const ERROR_MESSAGE_BLOCK_NODE_TYPE = 'error-message-block'
export const INSERT_ERROR_MESSAGE_BLOCK_COMMAND = createCommand<void>(
  'INSERT_ERROR_MESSAGE_BLOCK_COMMAND',
)
export const DELETE_ERROR_MESSAGE_COMMAND = createCommand<void>('DELETE_ERROR_MESSAGE_COMMAND')
