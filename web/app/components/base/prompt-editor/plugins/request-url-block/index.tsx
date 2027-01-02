import type { RequestURLBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import { DELETE_REQUEST_URL_BLOCK_COMMAND, INSERT_REQUEST_URL_BLOCK_COMMAND } from './commands'
import { $createRequestURLBlockNode, RequestURLBlockNode } from './node'

const RequestURLBlock = memo(({ onInsert, onDelete }: RequestURLBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([RequestURLBlockNode]))
      throw new Error('RequestURLBlockPlugin: RequestURLBlock not registered on editor')

    return mergeRegister(
      editor.registerCommand(
        INSERT_REQUEST_URL_BLOCK_COMMAND,
        () => {
          const contextBlockNode = $createRequestURLBlockNode()

          $insertInlineBlockNode(contextBlockNode)
          if (onInsert) onInsert()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
      editor.registerCommand(
        DELETE_REQUEST_URL_BLOCK_COMMAND,
        () => {
          if (onDelete) onDelete()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
    )
  }, [editor, onInsert, onDelete])

  return null
})
RequestURLBlock.displayName = 'RequestURLBlock'

export { RequestURLBlock }
