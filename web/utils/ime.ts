import type { KeyboardEvent as ReactKeyboardEvent } from 'react'

const IME_COMPOSITION_KEY_CODE = 229

/**
 * Returns whether a keyboard event is part of an IME composition sequence.
 * Safari can deliver keyCode 229 without `isComposing` or right after `compositionend`.
 */
export function isImeComposing(event: ReactKeyboardEvent | KeyboardEvent): boolean {
  const nativeEvent = 'nativeEvent' in event ? event.nativeEvent : event
  // oxlint-disable-next-line typescript/no-deprecated -- Safari reports IME composition through keyCode 229 without or after isComposing.
  return nativeEvent.isComposing || nativeEvent.keyCode === IME_COMPOSITION_KEY_CODE
}
