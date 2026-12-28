import { createCommand } from 'lexical'

export const INSERT_REQUEST_URL_BLOCK_COMMAND = createCommand<void>(
  'INSERT_REQUEST_URL_BLOCK_COMMAND',
)
export const DELETE_REQUEST_URL_BLOCK_COMMAND = createCommand<void>(
  'DELETE_REQUEST_URL_BLOCK_COMMAND',
)
