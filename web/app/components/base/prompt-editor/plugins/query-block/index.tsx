import type { QueryBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import { DELETE_QUERY_BLOCK_COMMAND, INSERT_QUERY_BLOCK_COMMAND } from './commands'
import { $createQueryBlockNode, QueryBlockNode } from './node'

const QueryBlock = memo(({ onInsert, onDelete }: QueryBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([QueryBlockNode]))
      throw new Error('QueryBlockPlugin: QueryBlock not registered on editor')

    return mergeRegister(
      editor.registerCommand(
        INSERT_QUERY_BLOCK_COMMAND,
        () => {
          const contextBlockNode = $createQueryBlockNode()

          $insertInlineBlockNode(contextBlockNode)
          if (onInsert) onInsert()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
      editor.registerCommand(
        DELETE_QUERY_BLOCK_COMMAND,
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
QueryBlock.displayName = 'QueryBlock'

export { QueryBlock }
