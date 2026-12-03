import { createCommand } from 'lexical'

export const INSERT_VARIABLE_BLOCK_COMMAND = createCommand<void>('INSERT_VARIABLE_BLOCK_COMMAND')
export const INSERT_VARIABLE_VALUE_BLOCK_COMMAND = createCommand<string>(
  'INSERT_VARIABLE_VALUE_BLOCK_COMMAND',
)
