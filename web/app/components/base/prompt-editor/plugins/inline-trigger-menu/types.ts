import type { NodeKey } from 'lexical'
import type { AriaAttributes } from 'react'

export type InlineTriggerRule = {
  /** Single character that starts an inline menu session (e.g. '/' or '{'). */
  char: string
  /** When true, the trigger must appear at the start of text or after whitespace. */
  requireBoundary?: boolean
  /** Maximum query characters allowed after the trigger. Defaults to 75. */
  maxLength?: number
}

export type InlineTriggerMatch = {
  trigger: string
  nodeKey: NodeKey
  /** Start offset of the trigger character inside its Lexical TextNode. */
  start: number
  /** Caret offset (exclusive end) inside its Lexical TextNode. */
  end: number
  /** Full matched substring including the trigger character. */
  text: string
  /** Query substring immediately following the trigger character. */
  query: string
}

export type InlineTriggerAnchor = {
  contextElement: Element
  getBoundingClientRect: () => DOMRect
}

export type InlineTriggerSession = InlineTriggerMatch & {
  /** Monotonic identifier incremented on every closed-to-open transition. */
  id: number
  anchor: InlineTriggerAnchor
}

export type InlineTriggerSpacingOptions = {
  /** Insert a leading space when replacing a trigger immediately after non-whitespace content. Defaults to false. */
  leadingSpace?: boolean
  /** Insert a trailing space after the inserted node when not followed by whitespace or punctuation. Defaults to false. */
  trailingSpace?: boolean
}

export type PromptEditorMenuAria = {
  controls?: string
  activeDescendant?: string
  hasPopup?: AriaAttributes['aria-haspopup']
}
