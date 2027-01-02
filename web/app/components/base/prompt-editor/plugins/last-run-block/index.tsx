import type { LastRunBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import { DELETE_LAST_RUN_COMMAND, INSERT_LAST_RUN_BLOCK_COMMAND } from './commands'
import { $createLastRunBlockNode, LastRunBlockNode } from './node'

const LastRunBlock = memo(({ onInsert, onDelete }: LastRunBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([LastRunBlockNode]))
      throw new Error('Last_RunBlockPlugin: Last_RunBlock not registered on editor')

    return mergeRegister(
      editor.registerCommand(
        INSERT_LAST_RUN_BLOCK_COMMAND,
        () => {
          const Node = $createLastRunBlockNode()

          $insertInlineBlockNode(Node)

          if (onInsert) onInsert()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
      editor.registerCommand(
        DELETE_LAST_RUN_COMMAND,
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
LastRunBlock.displayName = 'LastRunBlock'

export { LastRunBlock }
