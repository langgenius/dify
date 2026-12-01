import { createCommand } from 'lexical'

export const LAST_RUN_BLOCK_NODE_TYPE = 'last-run-block'
export const DELETE_LAST_RUN_COMMAND = createCommand<void>('DELETE_LAST_RUN_COMMAND')
