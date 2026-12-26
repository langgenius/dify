import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import {
  COMMAND_PRIORITY_HIGH,
  KEY_ARROW_DOWN_COMMAND,
  KEY_ARROW_LEFT_COMMAND,
  KEY_ARROW_RIGHT_COMMAND,
  KEY_ARROW_UP_COMMAND,
  KEY_DOWN_COMMAND,
  KEY_ENTER_COMMAND,
  KEY_ESCAPE_COMMAND,
  KEY_TAB_COMMAND,
} from 'lexical'
import { useEffect, useEffectEvent } from 'react'
import { useInlineTriggerMenuContext } from './context'

export type InlineMenuKeyboardHandlers = {
  open: boolean
  /** Return true if handled (prevents default editor behavior). */
  onArrowDown: () => boolean
  onArrowUp: () => boolean
  onHome?: () => boolean
  onEnd?: () => boolean
  onArrowRight?: () => boolean
  onArrowLeft?: () => boolean
  onEnter: () => boolean
  onTab?: (event: KeyboardEvent | null) => boolean
  onEscape: () => boolean
  onSpace?: () => boolean
}

type KeyboardHandlerKey = Exclude<keyof InlineMenuKeyboardHandlers, 'open'>

function hasAnyModifier(event: KeyboardEvent | null): boolean {
  return Boolean(event && (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey))
}

function hasCommandModifier(event: KeyboardEvent | null): boolean {
  return Boolean(event && (event.ctrlKey || event.metaKey || event.altKey))
}

function stopKeyboardEvent(event: KeyboardEvent | null) {
  if (!event) return
  event.preventDefault()
  event.stopImmediatePropagation()
}

/**
 * Single keyboard owner for an inline command menu while focus stays in the Lexical editor.
 * Registers Lexical commands at `COMMAND_PRIORITY_HIGH` so navigation/selection beats RichTextPlugin
 * on every platform (including Windows/Linux Home/End), preserves modified editor chords
 * (e.g. Ctrl+Home, Shift+Arrow, Cmd+Enter, Ctrl+Space), and passes through unhandled keys.
 */
export function useInlineMenuKeyboard(handlers: InlineMenuKeyboardHandlers) {
  const [editor] = useLexicalComposerContext()
  const { isComposingEvent } = useInlineTriggerMenuContext()

  const runHandler = useEffectEvent(
    (key: KeyboardHandlerKey, event: KeyboardEvent | null, skip = false) => {
      const handler = handlers[key] as ((event: KeyboardEvent | null) => boolean) | undefined
      if (isComposingEvent(event) || skip || !handler?.(event)) return false
      stopKeyboardEvent(event)
      return true
    },
  )

  useEffect(() => {
    if (!handlers.open) return

    return mergeRegister(
      editor.registerCommand(
        KEY_ARROW_DOWN_COMMAND,
        (event) => runHandler('onArrowDown', event, hasAnyModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_ARROW_UP_COMMAND,
        (event) => runHandler('onArrowUp', event, hasAnyModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_ARROW_RIGHT_COMMAND,
        (event) => runHandler('onArrowRight', event, hasAnyModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_ARROW_LEFT_COMMAND,
        (event) => runHandler('onArrowLeft', event, hasAnyModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_ENTER_COMMAND,
        (event) => runHandler('onEnter', event, hasAnyModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_TAB_COMMAND,
        (event) => runHandler('onTab', event, hasCommandModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_ESCAPE_COMMAND,
        (event) => runHandler('onEscape', event, hasCommandModifier(event)),
        COMMAND_PRIORITY_HIGH,
      ),
      editor.registerCommand(
        KEY_DOWN_COMMAND,
        (event) => {
          if (hasAnyModifier(event)) return false
          if (event.key === 'Home') return runHandler('onHome', event)
          if (event.key === 'End') return runHandler('onEnd', event)
          if (event.key === ' ') return runHandler('onSpace', event)
          return false
        },
        COMMAND_PRIORITY_HIGH,
      ),
    )
  }, [editor, handlers.open])
}
