import type { HistoryBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { noop } from 'es-toolkit/function'
import { $applyNodeReplacement } from 'lexical'
import { useEffect, useEffectEvent } from 'react'
import { HISTORY_PLACEHOLDER_TEXT } from '../../constants'
import { decoratorTransform } from '../../utils'
import { CustomTextNode } from '../custom-text/node'
import { $createHistoryBlockNode, HistoryBlockNode } from '../history-block/node'

const REGEX = new RegExp(HISTORY_PLACEHOLDER_TEXT)
const DEFAULT_HISTORY = { user: '', assistant: '' }

const getMatch = (text: string) => {
  const matchArr = REGEX.exec(text)

  if (matchArr === null) return null

  const startOffset = matchArr.index
  const endOffset = startOffset + HISTORY_PLACEHOLDER_TEXT.length
  return {
    end: endOffset,
    start: startOffset,
  }
}

const HistoryBlockReplacementBlock = ({
  history = DEFAULT_HISTORY,
  onEditRole = noop,
  onInsert,
}: HistoryBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([HistoryBlockNode]))
      throw new Error('HistoryBlockNodePlugin: HistoryBlockNode not registered on editor')
  }, [editor])

  const createHistoryBlockNode = useEffectEvent((): HistoryBlockNode => {
    if (onInsert) onInsert()
    return $applyNodeReplacement($createHistoryBlockNode(history, onEditRole))
  })

  useEffect(() => {
    REGEX.lastIndex = 0
    return mergeRegister(
      editor.registerNodeTransform(CustomTextNode, (textNode) =>
        decoratorTransform(textNode, getMatch, () => createHistoryBlockNode()),
      ),
    )
  }, [editor])

  return null
}

export default HistoryBlockReplacementBlock
