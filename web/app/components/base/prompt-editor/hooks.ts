import type { EntityMatch } from '@lexical/text'
import type { Klass, LexicalCommand, TextNode } from 'lexical'
import type { Dispatch, RefCallback, RefObject, SetStateAction } from 'react'
import type { CustomTextNode } from './plugins/custom-text/node'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useLexicalNodeSelection } from '@lexical/react/useLexicalNodeSelection'
import { mergeRegister } from '@lexical/utils'
import {
  $getNodeByKey,
  $getSelection,
  $isDecoratorNode,
  $isNodeSelection,
  $isRangeSelection,
  COMMAND_PRIORITY_LOW,
  KEY_BACKSPACE_COMMAND,
  KEY_DELETE_COMMAND,
} from 'lexical'
import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { registerLexicalTextEntity } from './utils'

type UseSelectOrDeleteOptions = {
  notifyOnRangeDelete?: boolean
  stopClickPropagation?: boolean
  onClick?: (event: MouseEvent) => void
}
type UseSelectOrDeleteHandler = <T extends HTMLElement = HTMLDivElement>(
  nodeKey: string,
  command?: LexicalCommand<void>,
  options?: UseSelectOrDeleteOptions,
) => [RefCallback<T>, boolean]
export const useSelectOrDelete: UseSelectOrDeleteHandler = <T extends HTMLElement = HTMLDivElement>(
  nodeKey: string,
  command?: LexicalCommand<void>,
  options?: UseSelectOrDeleteOptions,
) => {
  const notifyOnRangeDelete = options?.notifyOnRangeDelete ?? false
  const [element, setElement] = useState<T | null>(null)
  const [editor] = useLexicalComposerContext()
  const [isSelected, setSelected, clearSelection] = useLexicalNodeSelection(nodeKey)

  const handleDelete = useCallback(
    (event: KeyboardEvent) => {
      const selection = $getSelection()
      const selectedNode = selection?.getNodes().find((node) => node.getKey() === nodeKey)
      if (notifyOnRangeDelete && command && $isRangeSelection(selection) && selectedNode)
        editor.dispatchCommand(command, undefined)

      if (isSelected && $isNodeSelection(selection)) {
        event.preventDefault()
        const node = $getNodeByKey(nodeKey)
        if ($isDecoratorNode(node)) {
          if (command) editor.dispatchCommand(command, undefined)

          node.remove()
          return true
        }
      }

      return false
    },
    [isSelected, nodeKey, command, editor, notifyOnRangeDelete],
  )

  const handleSelect = useEffectEvent((e: MouseEvent) => {
    if (options?.stopClickPropagation) e.stopPropagation()
    if (!e.metaKey && !e.ctrlKey) {
      clearSelection()
      setSelected(true)
    }
    options?.onClick?.(e)
  })

  useEffect(() => {
    if (!element) return
    element.addEventListener('click', handleSelect)
    return () => {
      element.removeEventListener('click', handleSelect)
    }
  }, [element])
  useEffect(() => {
    return mergeRegister(
      editor.registerCommand(KEY_DELETE_COMMAND, handleDelete, COMMAND_PRIORITY_LOW),
      editor.registerCommand(KEY_BACKSPACE_COMMAND, handleDelete, COMMAND_PRIORITY_LOW),
    )
  }, [editor, clearSelection, handleDelete])

  return [setElement, isSelected]
}

type UseTriggerHandler = <T extends HTMLElement = HTMLDivElement>() => [
  RefObject<T | null>,
  boolean,
  Dispatch<SetStateAction<boolean>>,
]
export const useTrigger: UseTriggerHandler = <T extends HTMLElement = HTMLDivElement>() => {
  const triggerRef = useRef<T>(null)
  const [open, setOpen] = useState(false)
  const handleOpen = useCallback((e: MouseEvent) => {
    e.stopPropagation()
    setOpen((v) => !v)
  }, [])

  useEffect(() => {
    const trigger = triggerRef.current
    if (trigger) trigger.addEventListener('click', handleOpen)

    return () => {
      if (trigger) trigger.removeEventListener('click', handleOpen)
    }
  }, [handleOpen])

  return [triggerRef, open, setOpen]
}

export function useLexicalTextEntity<T extends TextNode>(
  getMatch: (text: string) => null | EntityMatch,
  targetNode: Klass<T>,
  createNode: (textNode: CustomTextNode) => T,
) {
  const [editor] = useLexicalComposerContext()

  useEffect(() => {
    return mergeRegister(...registerLexicalTextEntity(editor, getMatch, targetNode, createNode))
  }, [createNode, editor, getMatch, targetNode])
}
