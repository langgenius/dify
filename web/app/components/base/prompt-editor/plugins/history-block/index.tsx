import type { HistoryBlockType, RoleName } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { noop } from 'es-toolkit/function'
import { $insertNodes, COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { DELETE_HISTORY_BLOCK_COMMAND, INSERT_HISTORY_BLOCK_COMMAND } from './commands'
import { $createHistoryBlockNode, HistoryBlockNode } from './node'

const EMPTY_HISTORY: RoleName = { user: '', assistant: '' }

const HistoryBlock = memo(
  ({ history = EMPTY_HISTORY, onEditRole = noop, onInsert, onDelete }: HistoryBlockType) => {
    const [editor] = useLexicalComposerContext()

    useEffect(() => {
      if (!editor.hasNodes([HistoryBlockNode]))
        throw new Error('HistoryBlockPlugin: HistoryBlock not registered on editor')

      return mergeRegister(
        editor.registerCommand(
          INSERT_HISTORY_BLOCK_COMMAND,
          () => {
            const historyBlockNode = $createHistoryBlockNode(history, onEditRole)

            $insertNodes([historyBlockNode])

            if (onInsert) onInsert()

            return true
          },
          COMMAND_PRIORITY_EDITOR,
        ),
        editor.registerCommand(
          DELETE_HISTORY_BLOCK_COMMAND,
          () => {
            if (onDelete) onDelete()

            return true
          },
          COMMAND_PRIORITY_EDITOR,
        ),
      )
    }, [editor, history, onEditRole, onInsert, onDelete])

    return null
  },
)
HistoryBlock.displayName = 'HistoryBlock'

export { HistoryBlock }
