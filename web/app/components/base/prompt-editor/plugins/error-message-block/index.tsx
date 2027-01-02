import type { ErrorMessageBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import { DELETE_ERROR_MESSAGE_COMMAND, INSERT_ERROR_MESSAGE_BLOCK_COMMAND } from './commands'
import { $createErrorMessageBlockNode, ErrorMessageBlockNode } from './node'

const ErrorMessageBlock = memo(({ onInsert, onDelete }: ErrorMessageBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([ErrorMessageBlockNode]))
      throw new Error('ERROR_MESSAGEBlockPlugin: ERROR_MESSAGEBlock not registered on editor')

    return mergeRegister(
      editor.registerCommand(
        INSERT_ERROR_MESSAGE_BLOCK_COMMAND,
        () => {
          const Node = $createErrorMessageBlockNode()

          $insertInlineBlockNode(Node)

          if (onInsert) onInsert()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
      editor.registerCommand(
        DELETE_ERROR_MESSAGE_COMMAND,
        () => {
          if (onDelete) onDelete()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
    )
  }, [editor, onDelete, onInsert])

  return null
})
ErrorMessageBlock.displayName = 'ErrorMessageBlock'

export { ErrorMessageBlock }
