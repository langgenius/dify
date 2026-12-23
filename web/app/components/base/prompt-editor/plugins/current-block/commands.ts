import { createCommand } from 'lexical'

export const CURRENT_BLOCK_NODE_TYPE = 'current-block'
export const INSERT_CURRENT_BLOCK_COMMAND = createCommand<void>('INSERT_CURRENT_BLOCK_COMMAND')
export const DELETE_CURRENT_BLOCK_COMMAND = createCommand<void>('DELETE_CURRENT_BLOCK_COMMAND')
