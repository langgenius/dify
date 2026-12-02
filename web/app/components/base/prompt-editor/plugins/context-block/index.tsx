import type { ContextBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { noop } from 'es-toolkit/function'
import { $insertNodes, COMMAND_PRIORITY_EDITOR, createCommand } from 'lexical'
import { memo, useEffect } from 'react'
import { DELETE_CONTEXT_BLOCK_COMMAND } from './commands'
import { $createContextBlockNode, ContextBlockNode } from './node'

export const INSERT_CONTEXT_BLOCK_COMMAND = createCommand<void>('INSERT_CONTEXT_BLOCK_COMMAND')

const ContextBlock = memo(
  ({
    datasets = [],
    onAddContext = noop,
    onInsert,
    onDelete,
    canNotAddContext,
  }: ContextBlockType) => {
    const [editor] = useLexicalComposerContext()

    useEffect(() => {
      if (!editor.hasNodes([ContextBlockNode]))
        throw new Error('ContextBlockPlugin: ContextBlock not registered on editor')

      return mergeRegister(
        editor.registerCommand(
          INSERT_CONTEXT_BLOCK_COMMAND,
          () => {
            const contextBlockNode = $createContextBlockNode(
              datasets,
              onAddContext,
              canNotAddContext,
            )

            $insertNodes([contextBlockNode])

            if (onInsert) onInsert()

            return true
          },
          COMMAND_PRIORITY_EDITOR,
        ),
        editor.registerCommand(
          DELETE_CONTEXT_BLOCK_COMMAND,
          () => {
            if (onDelete) onDelete()

            return true
          },
          COMMAND_PRIORITY_EDITOR,
        ),
      )
    }, [editor, datasets, onAddContext, onInsert, onDelete, canNotAddContext])

    return null
  },
)
ContextBlock.displayName = 'ContextBlock'

export { ContextBlock }
export { default as ContextBlockReplacementBlock } from './context-block-replacement-block'
export { ContextBlockNode } from './node'
