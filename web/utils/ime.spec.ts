import type { KeyboardEvent as ReactKeyboardEvent } from 'react'
import { isImeComposing } from './ime'

type KeyboardEventInitLike = {
  key?: string
  isComposing?: boolean
  keyCode?: number
}

const createKeyboardEvent = (init: KeyboardEventInitLike) => new KeyboardEvent('keydown', init)

describe('isImeComposing', () => {
  it('returns true when native KeyboardEvent reports isComposing', () => {
    const event = createKeyboardEvent({ key: 'Enter', isComposing: true })
    expect(isImeComposing(event)).toBe(true)
  })

  it('returns true when Safari reports IME composition via keyCode 229', () => {
    const event = createKeyboardEvent({ key: 'Enter', keyCode: 229, isComposing: false })
    expect(isImeComposing(event)).toBe(true)
  })

  it('supports React synthetic keyboard events wrapping a nativeEvent', () => {
    const nativeComposing = createKeyboardEvent({ key: 'Enter', isComposing: true })
    const nativeSafariKeyCode = createKeyboardEvent({ key: 'Enter', keyCode: 229 })
    const nativePlain = createKeyboardEvent({ key: 'Enter', isComposing: false })

    expect(isImeComposing({ nativeEvent: nativeComposing } as ReactKeyboardEvent)).toBe(true)
    expect(isImeComposing({ nativeEvent: nativeSafariKeyCode } as ReactKeyboardEvent)).toBe(true)
    expect(isImeComposing({ nativeEvent: nativePlain } as ReactKeyboardEvent)).toBe(false)
  })

  it('returns false for regular keydown events outside IME composition', () => {
    const event = createKeyboardEvent({ key: 'Enter', keyCode: 13, isComposing: false })
    expect(isImeComposing(event)).toBe(false)
  })
})
