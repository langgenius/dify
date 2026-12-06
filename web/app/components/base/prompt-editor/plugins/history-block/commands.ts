import { createCommand } from 'lexical'

export const INSERT_HISTORY_BLOCK_COMMAND = createCommand<void>('INSERT_HISTORY_BLOCK_COMMAND')
export const DELETE_HISTORY_BLOCK_COMMAND = createCommand<void>('DELETE_HISTORY_BLOCK_COMMAND')
