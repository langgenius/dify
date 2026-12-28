import { createCommand } from 'lexical'

export const LAST_RUN_BLOCK_NODE_TYPE = 'last-run-block'
export const INSERT_LAST_RUN_BLOCK_COMMAND = createCommand<void>('INSERT_LAST_RUN_BLOCK_COMMAND')
export const DELETE_LAST_RUN_COMMAND = createCommand<void>('DELETE_LAST_RUN_COMMAND')
