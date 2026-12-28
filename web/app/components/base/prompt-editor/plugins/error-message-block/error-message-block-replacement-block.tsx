import type { ErrorMessageBlockType } from '../../types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { $applyNodeReplacement } from 'lexical'
import { memo, useEffect, useEffectEvent } from 'react'
import { ERROR_MESSAGE_PLACEHOLDER_TEXT } from '../../constants'
import { decoratorTransform } from '../../utils'
import { CustomTextNode } from '../custom-text/node'
import { $createErrorMessageBlockNode, ErrorMessageBlockNode } from './node'

const REGEX = new RegExp(ERROR_MESSAGE_PLACEHOLDER_TEXT)

const getMatch = (text: string) => {
  const matchArr = REGEX.exec(text)

  if (matchArr === null) return null

  const startOffset = matchArr.index
  const endOffset = startOffset + ERROR_MESSAGE_PLACEHOLDER_TEXT.length
  return {
    end: endOffset,
    start: startOffset,
  }
}

const ErrorMessageBlockReplacementBlock = ({ onInsert }: ErrorMessageBlockType) => {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    if (!editor.hasNodes([ErrorMessageBlockNode]))
      throw new Error('ErrorMessageBlockNodePlugin: ErrorMessageBlockNode not registered on editor')
  }, [editor])

  const createErrorMessageBlockNode = useEffectEvent((): ErrorMessageBlockNode => {
    if (onInsert) onInsert()
    return $applyNodeReplacement($createErrorMessageBlockNode())
  })

  useEffect(() => {
    REGEX.lastIndex = 0
    return mergeRegister(
      editor.registerNodeTransform(CustomTextNode, (textNode) =>
        decoratorTransform(textNode, getMatch, () => createErrorMessageBlockNode()),
      ),
    )
  }, [editor])

  return null
}

export default memo(ErrorMessageBlockReplacementBlock)
