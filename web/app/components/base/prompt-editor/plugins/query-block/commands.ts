import { createCommand } from 'lexical'

export const INSERT_QUERY_BLOCK_COMMAND = createCommand<void>('INSERT_QUERY_BLOCK_COMMAND')
export const DELETE_QUERY_BLOCK_COMMAND = createCommand<void>('DELETE_QUERY_BLOCK_COMMAND')
