import { createCommand } from 'lexical'

export const ERROR_MESSAGE_BLOCK_NODE_TYPE = 'error-message-block'
export const DELETE_ERROR_MESSAGE_COMMAND = createCommand<void>('DELETE_ERROR_MESSAGE_COMMAND')
