import type { CurrentBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import { DELETE_CURRENT_BLOCK_COMMAND, INSERT_CURRENT_BLOCK_COMMAND } from './commands'
import { $createCurrentBlockNode, CurrentBlockNode } from './node'

const CurrentBlock = memo(({ generatorType, onInsert, onDelete }: CurrentBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([CurrentBlockNode]))
      throw new Error('CURRENTBlockPlugin: CURRENTBlock not registered on editor')

    return mergeRegister(
      editor.registerCommand(
        INSERT_CURRENT_BLOCK_COMMAND,
        () => {
          const currentBlockNode = $createCurrentBlockNode(generatorType)

          $insertInlineBlockNode(currentBlockNode)

          if (onInsert) onInsert()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
      editor.registerCommand(
        DELETE_CURRENT_BLOCK_COMMAND,
        () => {
          if (onDelete) onDelete()

          return true
        },
        COMMAND_PRIORITY_EDITOR,
      ),
    )
  }, [editor, generatorType, onDelete, onInsert])

  return null
})
CurrentBlock.displayName = 'CurrentBlock'

export { CurrentBlock }
