import type { LexicalEditor, LexicalNode, TextNode } from 'lexical'
import type {
  InlineTriggerAnchor,
  InlineTriggerMatch,
  InlineTriggerRule,
  InlineTriggerSpacingOptions,
} from './types'
import {
  $createTextNode,
  $getNodeByKey,
  $getSelection,
  $insertNodes,
  $isElementNode,
  $isRangeSelection,
  $isTextNode,
} from 'lexical'

const DEFAULT_MAX_QUERY_LENGTH = 75
// Punctuation and template delimiters that attach directly to an inserted token without a gap.
const ATTACHING_PUNCTUATION_RE = /^[\p{Pe}\p{Pf}.,;:!?/\\'"`。，；：！？、]/u

type TextTriggerMatch = Omit<InlineTriggerMatch, 'nodeKey'>

type TrailingSpacingBehavior = 'insert-space' | 'reuse-existing' | 'none'

type NextSiblingKind = 'none' | 'whitespace' | 'punctuation' | 'content'

function classifyLeadingChar(text: string): Exclude<NextSiblingKind, 'none'> {
  if (!text) return 'content'
  if (/^\s/u.test(text)) return 'whitespace'
  if (ATTACHING_PUNCTUATION_RE.test(text)) return 'punctuation'
  return 'content'
}

/**
 * Pure opt-in spacing policy for inline trigger insertion (used by prose composers such as
 * AgentPromptEditor; defaults to exact insertion so template inputs like URLs, HTTP headers,
 * numeric indices, exact-match conditions, and CJK prompts are never mutated with extra spaces):
 * - Leading space (opt-in): added when immediately preceded by non-whitespace text or an inline chip.
 * - Trailing space (opt-in): reuses an existing following space (advancing the caret past it),
 *   skips adding a space before attaching punctuation/delimiters, and otherwise inserts one space
 *   with the caret strictly at the end.
 */
export function resolveInlineTriggerSpacing({
  prefix,
  suffix,
  hasPrevSibling = false,
  nextSiblingKind = 'none',
  leadingSpace = false,
  trailingSpace = false,
}: {
  prefix: string
  suffix: string
  hasPrevSibling?: boolean
  nextSiblingKind?: NextSiblingKind
  leadingSpace?: boolean
  trailingSpace?: boolean
}): { needsLeadingSpace: boolean; trailingBehavior: TrailingSpacingBehavior } {
  const needsLeadingSpace =
    leadingSpace && (prefix.length > 0 ? !/\s$/u.test(prefix) : hasPrevSibling)

  const followingKind: NextSiblingKind =
    suffix.length > 0 ? classifyLeadingChar(suffix) : nextSiblingKind

  let trailingBehavior: TrailingSpacingBehavior = 'none'
  if (trailingSpace) {
    if (followingKind === 'whitespace') trailingBehavior = 'reuse-existing'
    else if (followingKind !== 'punctuation') trailingBehavior = 'insert-space'
  }

  return { needsLeadingSpace, trailingBehavior }
}

function findRuleMatch(text: string, rule: InlineTriggerRule): TextTriggerMatch | null {
  const maxLength = rule.maxLength ?? DEFAULT_MAX_QUERY_LENGTH
  const minIndex = Math.max(0, text.length - 1 - maxLength)

  for (let index = text.length - 1; index >= minIndex; index--) {
    const ch = text[index]!
    if (ch === '\n' || ch === '\r') return null
    if (ch !== rule.char) continue

    if (rule.requireBoundary && index > 0 && !/\s/u.test(text[index - 1]!)) return null

    return {
      trigger: rule.char,
      start: index,
      end: text.length,
      text: text.slice(index),
      query: text.slice(index + 1),
    }
  }

  return null
}

/**
 * Finds the rightmost valid trigger match before the caret across all configured rules.
 * When multiple triggers match (for example `/{`), the closest trigger to the caret wins.
 */
export function findInlineTriggerMatch(
  text: string,
  rules: readonly InlineTriggerRule[],
  options?: { hasStartBoundary?: boolean },
): TextTriggerMatch | null {
  const hasStartBoundary = options?.hasStartBoundary ?? true
  let best: TextTriggerMatch | null = null

  for (const rule of rules) {
    const match = findRuleMatch(text, rule)
    if (!match) continue
    if (rule.requireBoundary && match.start === 0 && !hasStartBoundary) continue
    if (!best || match.start > best.start) best = match
  }

  return best
}

function isPrecededByTextEntity(node: TextNode, startOffset: number): boolean {
  if (startOffset !== 0) return false
  const prevSibling = node.getPreviousSibling()
  return $isTextNode(prevSibling) && prevSibling.isTextEntity()
}

function hasWhitespaceBeforeNodeStart(node: TextNode): boolean {
  const prevSibling = node.getPreviousSibling()
  if (!prevSibling) return true
  return $isTextNode(prevSibling) && /\s$/u.test(prevSibling.getTextContent())
}

function resolveSimpleTextAnchor(): { node: TextNode; offset: number } | null {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return null

  const { anchor } = selection
  const anchorNode = anchor.getNode()

  if (anchor.type === 'text') {
    if (!$isTextNode(anchorNode) || !anchorNode.isSimpleText()) return null
    if (anchor.offset === 0) {
      const previousSibling = anchorNode.getPreviousSibling()
      if ($isTextNode(previousSibling) && previousSibling.isSimpleText())
        return { node: previousSibling, offset: previousSibling.getTextContentSize() }
    }
    return { node: anchorNode, offset: anchor.offset }
  }

  if (anchor.type === 'element' && $isElementNode(anchorNode) && anchor.offset > 0) {
    const previousChild = anchorNode.getChildAtIndex(anchor.offset - 1)
    if ($isTextNode(previousChild) && previousChild.isSimpleText())
      return { node: previousChild, offset: previousChild.getTextContentSize() }
  }

  return null
}

export function $readInlineTriggerMatch(
  rules: readonly InlineTriggerRule[],
  options?: { ignoreEntityBoundary?: boolean },
): InlineTriggerMatch | null {
  if (!rules.length) return null

  const resolved = resolveSimpleTextAnchor()
  if (!resolved) return null

  const { node, offset } = resolved
  const textBeforeCaret = node.getTextContent().slice(0, offset)
  const best = findInlineTriggerMatch(textBeforeCaret, rules, {
    hasStartBoundary: hasWhitespaceBeforeNodeStart(node),
  })

  if (!best) return null

  if (!options?.ignoreEntityBoundary && isPrecededByTextEntity(node, best.start)) return null

  return {
    ...best,
    nodeKey: node.getKey(),
  }
}

export function getTriggerMatchSignature(match: InlineTriggerMatch): string {
  return `${match.nodeKey}:${match.trigger}:${match.start}:${match.text}`
}

function findDomTextOffset(
  container: Node,
  targetOffset: number,
): { node: Text; offset: number } | null {
  if (container.nodeType === Node.TEXT_NODE) {
    const textNode = container as Text
    const length = textNode.data.length
    if (targetOffset <= length) return { node: textNode, offset: targetOffset }
    return null
  }

  let remaining = targetOffset
  const walker = container.ownerDocument?.createTreeWalker(container, NodeFilter.SHOW_TEXT)
  if (!walker) return null

  let current = walker.nextNode() as Text | null
  while (current) {
    const length = current.data.length
    if (remaining < length || (remaining === length && length > 0))
      return { node: current, offset: remaining }
    remaining -= length
    current = walker.nextNode() as Text | null
  }

  return null
}

function getLastDomTextNode(node: Node): Text | null {
  if (node.nodeType === Node.TEXT_NODE) return node as Text
  for (let index = node.childNodes.length - 1; index >= 0; index--) {
    const found = getLastDomTextNode(node.childNodes.item(index))
    if (found) return found
  }
  return null
}

function getPreferredRangeRect(range: Range): DOMRect | null {
  const rects = range.getClientRects()
  const rect = rects.length > 0 ? rects[rects.length - 1]! : range.getBoundingClientRect()
  return rect.width > 0 && rect.height > 0 ? rect : null
}

export function createTriggerRangeAnchor(
  editor: LexicalEditor,
  root: HTMLElement,
  match: InlineTriggerMatch,
): InlineTriggerAnchor {
  const ownerDocument = root.ownerDocument
  let pinnedRange: Range | null = null

  // Primary path: resolve directly from Lexical's reconciled DOM element for `match.nodeKey`.
  // Works reliably after programmatic updates (e.g. multi-line toolbar open) and sibling fallbacks.
  const matchedDomElement = editor.getElementByKey(match.nodeKey)
  if (matchedDomElement && root.contains(matchedDomElement)) {
    const point = findDomTextOffset(matchedDomElement, match.start)
    if (point) {
      const range = ownerDocument.createRange()
      const start = Math.min(point.offset, point.node.data.length)
      range.setStart(point.node, start)
      range.setEnd(point.node, Math.min(start + 1, point.node.data.length))
      pinnedRange = range
    }
  }

  if (!pinnedRange) {
    const selection = ownerDocument.getSelection()
    const matchLength = match.text.length
    if (selection && selection.rangeCount > 0 && selection.anchorNode) {
      const anchorNode = selection.anchorNode
      if (root.contains(anchorNode)) {
        if (anchorNode.nodeType === Node.TEXT_NODE && selection.anchorOffset >= matchLength) {
          const start = selection.anchorOffset - matchLength
          const range = ownerDocument.createRange()
          range.setStart(anchorNode, start)
          range.setEnd(anchorNode, Math.min(start + 1, (anchorNode.textContent ?? '').length))
          pinnedRange = range
        } else if (anchorNode.nodeType === Node.ELEMENT_NODE && selection.anchorOffset > 0) {
          const prevChild = anchorNode.childNodes.item(selection.anchorOffset - 1)
          const textNode = prevChild ? getLastDomTextNode(prevChild) : null
          const textLength = textNode?.textContent?.length ?? 0
          if (textNode && textLength >= matchLength) {
            const start = textLength - matchLength
            const range = ownerDocument.createRange()
            range.setStart(textNode, start)
            range.setEnd(textNode, Math.min(start + 1, textLength))
            pinnedRange = range
          }
        } else {
          pinnedRange = selection.getRangeAt(0).cloneRange()
        }
      }
    }
  }

  let contextElement: Element = root
  if (pinnedRange) {
    const container = pinnedRange.startContainer
    const containerElement =
      container.nodeType === Node.ELEMENT_NODE ? (container as Element) : container.parentElement
    if (containerElement && root.contains(containerElement)) contextElement = containerElement
  }

  return {
    contextElement,
    getBoundingClientRect: () => {
      if (pinnedRange && pinnedRange.startContainer.isConnected) {
        const pinnedRect = getPreferredRangeRect(pinnedRange)
        if (pinnedRect) return pinnedRect
      }
      const liveSelection = ownerDocument.getSelection()
      if (
        liveSelection &&
        liveSelection.rangeCount > 0 &&
        liveSelection.anchorNode &&
        root.contains(liveSelection.anchorNode)
      ) {
        const liveRect = liveSelection.getRangeAt(0).getBoundingClientRect()
        if (liveRect.width > 0 || liveRect.height > 0) return liveRect
      }
      return root.getBoundingClientRect()
    },
  }
}

/**
 * Places a collapsed selection immediately after an inline Lexical node.
 * Unlike bare `node.selectNext()` (which passes `undefined` offsets and jumps to the end of the
 * next TextNode), this explicitly selects offset `0` of a following TextNode or the parent slot
 * directly after `node`.
 */
export function $placeCaretAfterNode(node: LexicalNode): void {
  const nextSibling = node.getNextSibling()
  if ($isTextNode(nextSibling)) {
    nextSibling.select(0, 0)
    return
  }

  const parent = node.getParent()
  if (parent) {
    const nextIndex = node.getIndexWithinParent() + 1
    parent.select(nextIndex, nextIndex)
  }
}

/**
 * Inserts an inline block DecoratorNode at the active selection and places the caret strictly
 * after it.
 */
export function $insertInlineBlockNode(node: LexicalNode): void {
  $insertNodes([node])
  $placeCaretAfterNode(node)
}

function getNextSiblingKind(node: TextNode): NextSiblingKind {
  const nextSibling = node.getNextSibling()
  if (!nextSibling) return 'none'
  if ($isTextNode(nextSibling)) {
    const text = nextSibling.getTextContent()
    return text.length > 0 ? classifyLeadingChar(text) : 'none'
  }
  return 'content'
}

function $advanceCaretPastSingleSpace(): void {
  const selection = $getSelection()
  if (!$isRangeSelection(selection) || !selection.isCollapsed()) return

  const { anchor } = selection
  const anchorNode = anchor.getNode()
  if (anchor.type === 'text' && $isTextNode(anchorNode)) {
    const text = anchorNode.getTextContent()
    if (anchor.offset < text.length && /^\s/u.test(text[anchor.offset]!))
      anchorNode.select(anchor.offset + 1, anchor.offset + 1)
    return
  }

  if (anchor.type === 'element' && $isElementNode(anchorNode)) {
    const nextChild = anchorNode.getChildAtIndex(anchor.offset)
    if ($isTextNode(nextChild) && /^\s/u.test(nextChild.getTextContent()[0] ?? ''))
      nextChild.select(1, 1)
  }
}

/**
 * Atomically replaces an inline trigger match inside ONE discrete Lexical transaction:
 * 1. Removes the matched trigger + query slice.
 * 2. Applies opt-in smart leading spacing if configured.
 * 3. Runs `insert()` synchronously in the same transaction (either returning nodes to insert or
 *    dispatching a Lexical insert command).
 * 4. Applies opt-in smart trailing spacing and guarantees the caret rests strictly after the
 *    inserted node/space so one Undo restores the exact trigger text.
 */
export function replaceInlineTriggerMatch(
  editor: LexicalEditor,
  match: InlineTriggerMatch,
  insert: () => LexicalNode[] | void,
  options?: InlineTriggerSpacingOptions & {
    /** Called inside the same Lexical update if `match` is no longer present in the document. */
    onFallback?: () => void
  },
): void {
  editor.update(
    () => {
      const node = $getNodeByKey(match.nodeKey)
      if (!$isTextNode(node)) {
        options?.onFallback?.()
        return
      }

      const text = node.getTextContent()
      if (text.slice(match.start, match.end) !== match.text) {
        options?.onFallback?.()
        return
      }

      const prefix = text.slice(0, match.start)
      const suffix = text.slice(match.end)
      const { needsLeadingSpace, trailingBehavior } = resolveInlineTriggerSpacing({
        prefix,
        suffix,
        hasPrevSibling: node.getPreviousSibling() !== null,
        nextSiblingKind: suffix.length === 0 ? getNextSiblingKind(node) : 'none',
        leadingSpace: options?.leadingSpace ?? false,
        trailingSpace: options?.trailingSpace ?? false,
      })

      const blockParent = node.getTopLevelElement()
      const selection = node.select(match.start, match.end)
      if (needsLeadingSpace) selection.insertNodes([$createTextNode(' ')])
      else selection.removeText()

      const beforeChildKeys =
        blockParent && $isElementNode(blockParent) ? blockParent.getChildrenKeys().join(',') : ''
      const beforeBlockText = blockParent?.getTextContent() ?? ''

      const returnedNodes = insert()
      if (returnedNodes && returnedNodes.length > 0) {
        $insertNodes(returnedNodes)
        $placeCaretAfterNode(returnedNodes[returnedNodes.length - 1]!)
      }

      const afterChildKeys =
        blockParent && $isElementNode(blockParent) ? blockParent.getChildrenKeys().join(',') : ''
      const afterBlockText = blockParent?.getTextContent() ?? ''
      const didInsertNodes =
        Boolean(returnedNodes?.length) ||
        afterChildKeys !== beforeChildKeys ||
        afterBlockText !== beforeBlockText

      if (didInsertNodes) {
        if (trailingBehavior === 'insert-space') {
          const trailingSpaceNode = $createTextNode(' ')
          $insertNodes([trailingSpaceNode])
          trailingSpaceNode.selectEnd()
        } else if (trailingBehavior === 'reuse-existing') {
          $advanceCaretPastSingleSpace()
        }
      }
    },
    { discrete: true },
  )
}
