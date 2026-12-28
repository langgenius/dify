import type { ContextBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { noop } from 'es-toolkit/function'
import { COMMAND_PRIORITY_EDITOR } from 'lexical'
import { memo, useEffect } from 'react'
import { $insertInlineBlockNode } from '../inline-trigger-menu/match'
import { DELETE_CONTEXT_BLOCK_COMMAND, INSERT_CONTEXT_BLOCK_COMMAND } from './commands'
import { $createContextBlockNode, ContextBlockNode } from './node'

const EMPTY_DATASETS: NonNullable<ContextBlockType['datasets']> = []

const ContextBlock = memo(
  ({
    datasets = EMPTY_DATASETS,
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

            $insertInlineBlockNode(contextBlockNode)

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
