import type { LexicalNode } from 'lexical'
import type { RefObject } from 'react'
import type {
  InlineTriggerMatch,
  InlineTriggerRule,
  InlineTriggerSession,
  InlineTriggerSpacingOptions,
} from './types'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { mergeRegister } from '@lexical/utils'
import { BLUR_COMMAND, COMMAND_PRIORITY_LOW, SKIP_DOM_SELECTION_TAG } from 'lexical'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import {
  $readInlineTriggerMatch,
  createTriggerRangeAnchor,
  getTriggerMatchSignature,
  replaceInlineTriggerMatch,
} from './match'

const SAFARI_COMPOSITION_END_WINDOW_MS = 50
const CLIPPING_OVERFLOW_RE = /auto|scroll|hidden|clip/u

// Matches `@base-ui/utils/platform` (`platform.engine.webkit`): detects WebKit (Safari and all
// iOS browsers) via legacy `-webkit-backdrop-filter` support while excluding Blink and Gecko.
function isWebKitEngine(): boolean {
  return typeof CSS !== 'undefined' && Boolean(CSS.supports?.('-webkit-backdrop-filter:none'))
}

function isRectClippedByAncestors(rect: DOMRect, root: HTMLElement): boolean {
  if (rect.width === 0 && rect.height === 0) return false

  const ownerDocument = root.ownerDocument
  const ownerWindow = ownerDocument.defaultView
  let clipTop = 0
  let clipLeft = 0
  let clipBottom = ownerWindow?.innerHeight ?? Number.POSITIVE_INFINITY
  let clipRight = ownerWindow?.innerWidth ?? Number.POSITIVE_INFINITY

  let current: Element | null = root
  while (current && current !== ownerDocument.documentElement && current !== ownerDocument.body) {
    const style = ownerWindow?.getComputedStyle(current)
    if (
      style &&
      (CLIPPING_OVERFLOW_RE.test(style.overflow) ||
        CLIPPING_OVERFLOW_RE.test(style.overflowX) ||
        CLIPPING_OVERFLOW_RE.test(style.overflowY))
    ) {
      const box = current.getBoundingClientRect()
      clipTop = Math.max(clipTop, box.top)
      clipLeft = Math.max(clipLeft, box.left)
      clipBottom = Math.min(clipBottom, box.bottom)
      clipRight = Math.min(clipRight, box.right)
    }
    current = current.parentElement
  }

  return (
    rect.bottom <= clipTop ||
    rect.top >= clipBottom ||
    rect.right <= clipLeft ||
    rect.left >= clipRight
  )
}

type UseInlineTriggerMenuOptions = {
  triggers: readonly InlineTriggerRule[]
  enabled?: boolean
  ignoreEntityBoundary?: boolean
  /** Return true when focus moved to an element owned by this menu (for example the popup or a nested child popup). */
  isInsideMenu?: (target: Node) => boolean
  onSessionChange?: (session: InlineTriggerSession | null) => void
}

export type InlineTriggerMenuController = {
  session: InlineTriggerSession | null
  sessionRef: RefObject<InlineTriggerSession | null>
  isComposingEvent: (event: Event | null | undefined) => boolean
  dismiss: () => void
  clearSession: () => void
  openImperatively: (match: InlineTriggerMatch) => InlineTriggerSession | null
  replaceMatch: (
    insert: () => LexicalNode[] | void,
    options?: InlineTriggerSpacingOptions & { match?: InlineTriggerMatch | null },
  ) => void
}

export function useInlineTriggerMenu({
  triggers,
  enabled = true,
  ignoreEntityBoundary = false,
  isInsideMenu,
  onSessionChange,
}: UseInlineTriggerMenuOptions): InlineTriggerMenuController {
  const [editor] = useLexicalComposerContext()
  const [session, setSession] = useState<InlineTriggerSession | null>(null)
  const sessionRef = useRef<InlineTriggerSession | null>(null)
  const nextSessionIdRef = useRef(0)
  const dismissedSignatureRef = useRef<string | null>(null)
  const imperativeSignatureRef = useRef<string | null>(null)
  const lastCompositionEndAtRef = useRef<number | null>(null)
  const checkInsideMenu = useEffectEvent((target: Node) => Boolean(isInsideMenu?.(target)))

  const commitSession = (next: Omit<InlineTriggerSession, 'id'> | null) => {
    const prev = sessionRef.current
    if (
      prev === next ||
      (prev &&
        next &&
        prev.nodeKey === next.nodeKey &&
        prev.trigger === next.trigger &&
        prev.start === next.start &&
        prev.end === next.end &&
        prev.text === next.text)
    )
      return

    const resolved: InlineTriggerSession | null = next
      ? {
          ...next,
          id: prev ? prev.id : ++nextSessionIdRef.current,
        }
      : null

    sessionRef.current = resolved
    setSession(resolved)
    onSessionChange?.(resolved)
  }

  const syncSession = useEffectEvent(commitSession)

  const clearSession = () => {
    dismissedSignatureRef.current = null
    imperativeSignatureRef.current = null
    commitSession(null)
  }

  const dismiss = () => {
    const current = sessionRef.current
    dismissedSignatureRef.current = current ? getTriggerMatchSignature(current) : null
    imperativeSignatureRef.current = null
    commitSession(null)
  }

  const openImperatively = (match: InlineTriggerMatch): InlineTriggerSession | null => {
    const root = editor.getRootElement()
    if (!root) return null
    dismissedSignatureRef.current = null
    imperativeSignatureRef.current = getTriggerMatchSignature(match)
    commitSession({
      ...match,
      anchor: createTriggerRangeAnchor(editor, root, match),
    })
    return sessionRef.current
  }

  const replaceMatch = (
    insert: () => LexicalNode[] | void,
    options?: InlineTriggerSpacingOptions & { match?: InlineTriggerMatch | null },
  ) => {
    const match = options?.match ?? sessionRef.current
    if (!match) return

    clearSession()
    replaceInlineTriggerMatch(editor, match, insert, options)
  }

  const isComposingEvent = (event: Event | null | undefined): boolean => {
    if (editor.isComposing()) return true
    if (event && 'isComposing' in event && Boolean(event.isComposing)) return true
    // Safari (WebKit bug 165004) can dispatch `compositionend` before the confirming `keydown`.
    const lastEnd = lastCompositionEndAtRef.current
    if (
      isWebKitEngine() &&
      event &&
      lastEnd !== null &&
      Math.abs(event.timeStamp - lastEnd) < SAFARI_COMPOSITION_END_WINDOW_MS
    )
      return true
    return false
  }

  useEffect(() => {
    if (!enabled || !triggers.length) {
      dismissedSignatureRef.current = null
      imperativeSignatureRef.current = null
      syncSession(null)
      return
    }

    const applyMatch = (match: InlineTriggerMatch | null) => {
      const root = editor.getRootElement()
      if (!root) {
        dismissedSignatureRef.current = null
        imperativeSignatureRef.current = null
        syncSession(null)
        return
      }

      if (!match) {
        const current = sessionRef.current
        if (current && imperativeSignatureRef.current === getTriggerMatchSignature(current)) return
        dismissedSignatureRef.current = null
        imperativeSignatureRef.current = null
        syncSession(null)
        return
      }

      const signature = getTriggerMatchSignature(match)
      if (dismissedSignatureRef.current === signature) return
      dismissedSignatureRef.current = null
      imperativeSignatureRef.current = null

      const current = sessionRef.current
      // Keep the anchor pinned to the trigger start while typing the query on the same trigger;
      // moving the caret to a different trigger (e.g. another line) creates a fresh Range anchor.
      const reuseAnchor =
        current &&
        current.nodeKey === match.nodeKey &&
        current.trigger === match.trigger &&
        current.start === match.start

      syncSession({
        ...match,
        anchor: reuseAnchor ? current.anchor : createTriggerRangeAnchor(editor, root, match),
      })
    }

    // Rely strictly on `registerUpdateListener` (never `SELECTION_CHANGE_COMMAND`): Lexical runs
    // update listeners after `$reconcileRoot` and `$updateDOMSelection`, ensuring DOM text nodes
    // and ranges match the committed EditorState and respecting `SKIP_DOM_SELECTION_TAG`.
    return mergeRegister(
      editor.registerUpdateListener(({ editorState, tags }) => {
        if (tags.has(SKIP_DOM_SELECTION_TAG)) return
        if (!editor.isEditable()) {
          dismissedSignatureRef.current = null
          imperativeSignatureRef.current = null
          syncSession(null)
          return
        }
        if (editor.isComposing()) return
        const match = editorState.read(() =>
          $readInlineTriggerMatch(triggers, {
            ignoreEntityBoundary,
          }),
        )
        applyMatch(match)
      }),
      editor.registerCommand(
        BLUR_COMMAND,
        (event) => {
          if (!sessionRef.current) return false
          const relatedTarget = event?.relatedTarget as Node | null
          if (relatedTarget && checkInsideMenu(relatedTarget)) return false
          const current = sessionRef.current
          dismissedSignatureRef.current = getTriggerMatchSignature(current)
          imperativeSignatureRef.current = null
          syncSession(null)
          return false
        },
        COMMAND_PRIORITY_LOW,
      ),
      editor.registerEditableListener((isEditable) => {
        if (!isEditable) {
          dismissedSignatureRef.current = null
          imperativeSignatureRef.current = null
          syncSession(null)
        }
      }),
    )
  }, [editor, enabled, ignoreEntityBoundary, triggers])

  const isSessionOpen = session !== null

  // Single owner for active-session DOM listeners: compositionend (IME guard) and
  // scroll-out-of-view dismissal when the trigger leaves any clipping scroll container or viewport.
  useEffect(() => {
    if (!isSessionOpen) return
    const root = editor.getRootElement()
    if (!root) return

    const ownerDocument = root.ownerDocument

    const handleCompositionEnd = (event: CompositionEvent) => {
      lastCompositionEndAtRef.current = event.timeStamp
    }

    const handleScroll = (event: Event) => {
      const current = sessionRef.current
      if (!current) return

      const target = event.target
      const affectsEditor =
        target === ownerDocument ||
        target === ownerDocument.documentElement ||
        (target instanceof Element && (target === root || target.contains(root)))
      if (!affectsEditor) return

      const anchorRect = current.anchor.getBoundingClientRect()
      if (isRectClippedByAncestors(anchorRect, root)) {
        dismissedSignatureRef.current = getTriggerMatchSignature(current)
        imperativeSignatureRef.current = null
        syncSession(null)
      }
    }

    root.addEventListener('compositionend', handleCompositionEnd)
    ownerDocument.addEventListener('scroll', handleScroll, { capture: true, passive: true })
    return () => {
      root.removeEventListener('compositionend', handleCompositionEnd)
      ownerDocument.removeEventListener('scroll', handleScroll, true)
    }
  }, [editor, isSessionOpen])

  return {
    session,
    sessionRef,
    isComposingEvent,
    dismiss,
    clearSession,
    openImperatively,
    replaceMatch,
  }
}
