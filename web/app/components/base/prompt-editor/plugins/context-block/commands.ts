import { createCommand } from 'lexical'

export const INSERT_CONTEXT_BLOCK_COMMAND = createCommand<void>('INSERT_CONTEXT_BLOCK_COMMAND')
export const DELETE_CONTEXT_BLOCK_COMMAND = createCommand<void>('DELETE_CONTEXT_BLOCK_COMMAND')
