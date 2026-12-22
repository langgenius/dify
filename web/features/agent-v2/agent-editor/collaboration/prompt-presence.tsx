'use client'

import type { ElementNode, LexicalNode } from 'lexical'
import type { AgentPresence } from './client'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { createDOMRange, createRectsFromDOMRange } from '@lexical/selection'
import {
  $getRoot,
  $getSelection,
  $isElementNode,
  $isRangeSelection,
  $isRootNode,
  $isTextNode,
} from 'lexical'
import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { getUserColor } from '@/app/components/workflow/collaboration/utils/user-color'
import { getOtherEditorTabs, useAgentCollaborationContext } from './context'

type PromptCursor = AgentPresence & { cursor: NonNullable<AgentPresence['cursor']> }

type CursorPosition = {
  id: string
  name: string
  color: string
  caret: DOMRect
  selection: Array<Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>>
}

function caretBounds(range: Range, fallback: DOMRect) {
  const rect = range.getClientRects()[0]
  if (rect) return rect
  // A collapsed range immediately after a reference has no text rect.
  const previous = range.startContainer.childNodes[range.startOffset - 1]
  if (previous instanceof HTMLElement) {
    const bounds = previous.getBoundingClientRect()
    return new DOMRect(bounds.right, bounds.top, 0, bounds.height)
  }
  return range.startContainer instanceof HTMLElement
    ? range.startContainer.getBoundingClientRect()
    : fallback
}

function promptText() {
  return $getRoot()
    .getChildren()
    .map((node) => node.getTextContent())
    .join('\n')
}

// Prompt paragraphs are separated by one newline. Inline references are atomic
// even when their displayed label is shorter than the stored token.
function promptPoint(node: ElementNode, offset: number): { node: LexicalNode; offset: number } {
  const children = node.getChildren()
  const separator = $isRootNode(node) ? 1 : 0
  let remaining = offset
  for (const [index, child] of children.entries()) {
    const length = child.getTextContentSize()
    if (remaining <= length) {
      if ($isElementNode(child)) return promptPoint(child, remaining)
      if ($isTextNode(child)) return { node: child, offset: remaining }
      return { node, offset: remaining === 0 ? index : index + 1 }
    }
    remaining -= length + separator
  }
  return { node, offset: children.length }
}

function pointOffset(
  node: LexicalNode,
  target: LexicalNode,
  offset: number,
): { found: boolean; offset: number } {
  if (node.getKey() === target.getKey()) {
    const point = $isElementNode(node)
      ? node
          .getChildren()
          .slice(0, offset)
          .reduce((total, child) => total + child.getTextContent().length, 0)
      : offset
    return { found: true, offset: point }
  }
  if (!$isElementNode(node)) return { found: false, offset: node.getTextContent().length }
  let total = 0
  for (const child of node.getChildren()) {
    const point = pointOffset(child, target, offset)
    if (point.found) return { found: true, offset: total + point.offset }
    total += point.offset
  }
  return { found: false, offset: total }
}

function rootOffset(target: LexicalNode, offset: number) {
  const root = $getRoot()
  if (target.getKey() === root.getKey())
    return root
      .getChildren()
      .slice(0, offset)
      .reduce((total, child) => total + child.getTextContent().length + 1, 0)
  let total = 0
  for (const child of root.getChildren()) {
    const point = pointOffset(child, target, offset)
    if (point.found) return total + point.offset
    total += point.offset + 1
  }
  return total
}

/** Keep Lexical's real before/after text as the edit baseline, including input queued around a remote update. */
export function AgentPromptPresence({ enabled: editorEnabled = true }: { enabled?: boolean }) {
  const [editor] = useLexicalComposerContext()
  const collaboration = useAgentCollaborationContext()
  const applyPrompt = collaboration?.applyPrompt
  const setPresence = collaboration?.setPresence
  const enabled = editorEnabled && collaboration?.enabled && !!collaboration.config
  const configPrompt = collaboration?.config?.prompt?.system_prompt

  useLayoutEffect(() => {
    if (!enabled) return
    return editor.registerUpdateListener(({ editorState, prevEditorState }) => {
      const previous = prevEditorState.read(promptText)
      const next = editorState.read(promptText)
      if (next !== previous && next !== configPrompt) applyPrompt?.(previous, next)
      editorState.read(() => {
        if (!editor.getRootElement()?.contains(document.activeElement)) return
        const selection = $getSelection()
        if (!$isRangeSelection(selection)) return
        const anchor = rootOffset(selection.anchor.getNode(), selection.anchor.offset)
        const focus = rootOffset(selection.focus.getNode(), selection.focus.offset)
        setPresence?.('prompt', {
          anchor: Array.from(next.slice(0, anchor)).length,
          focus: Array.from(next.slice(0, focus)).length,
        })
      })
    })
  }, [applyPrompt, configPrompt, editor, enabled, setPresence])

  if (!enabled) return null
  const cursors = getOtherEditorTabs(collaboration, 'prompt').filter(
    (user): user is PromptCursor => !!user.cursor,
  )
  return cursors.length ? <RemotePromptCursors users={cursors} /> : null
}

function RemotePromptCursors({ users }: { users: PromptCursor[] }) {
  const [editor] = useLexicalComposerContext()
  const [positions, setPositions] = useState<CursorPosition[]>([])
  const selectionLayerRef = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const renderCursors = () => {
      editor.getEditorState().read(() => {
        const root = editor.getRootElement()
        const layer = selectionLayerRef.current
        if (!root || !layer) {
          setPositions([])
          return
        }
        const rootRect = root.getBoundingClientRect()
        const origin = layer.getBoundingClientRect()
        const characters = Array.from(promptText())
        const pointAt = (index: number) =>
          promptPoint($getRoot(), characters.slice(0, index).join('').length)
        const nextPositions: CursorPosition[] = []
        for (const user of users) {
          const { anchor, focus } = user.cursor
          const end = pointAt(focus)
          const start = anchor === focus ? end : pointAt(anchor)
          const range = createDOMRange(editor, start.node, start.offset, end.node, end.offset)
          if (!range) continue
          const selection =
            anchor === focus
              ? []
              : createRectsFromDOMRange(editor, range)
                  .filter((rect) => rect.width > 0 && rect.height > 0)
                  .map(({ left, top, width, height }) => ({
                    left: left - origin.left,
                    top: top - origin.top,
                    width,
                    height,
                  }))
          // DOM ranges are ordered, but the caret follows the moving end of a backwards selection.
          range.collapse(focus < anchor)
          const caret = caretBounds(range, rootRect)
          if (caret.bottom < rootRect.top || caret.top > rootRect.bottom) continue
          nextPositions.push({
            id: user.session_id,
            name: user.name,
            color: getUserColor(user.user_id),
            caret,
            selection,
          })
        }
        setPositions(nextPositions)
      })
    }
    const unregister = editor.registerUpdateListener(renderCursors)
    const observer = new ResizeObserver(renderCursors)
    const root = editor.getRootElement()
    if (root) observer.observe(root)
    document.addEventListener('scroll', renderCursors, true)
    window.addEventListener('resize', renderCursors)
    renderCursors()
    return () => {
      unregister()
      observer.disconnect()
      document.removeEventListener('scroll', renderCursors, true)
      window.removeEventListener('resize', renderCursors)
    }
  }, [editor, users])

  return (
    <>
      <div
        ref={selectionLayerRef}
        className="pointer-events-none absolute inset-0 overflow-hidden"
        aria-hidden
      >
        {positions.flatMap(({ id, color, selection }) =>
          selection.map((rect) => (
            <span
              key={`${id}-${rect.top}-${rect.left}`}
              data-testid="agent-prompt-selection"
              className="absolute opacity-20"
              style={{ ...rect, backgroundColor: color }}
            />
          )),
        )}
      </div>
      {positions.length > 0 &&
        createPortal(
          <div className="pointer-events-none fixed inset-0 z-40" aria-live="off">
            {positions.map((position) => (
              <span
                key={position.id}
                role="img"
                aria-label={position.name}
                className="absolute border-s-2"
                style={{
                  left: position.caret.left,
                  top: position.caret.top,
                  height: position.caret.height || 18,
                  borderColor: position.color,
                }}
              >
                <span
                  className="absolute inset-s-0 -top-4 rounded-sm px-1 text-xs text-white"
                  style={{ backgroundColor: position.color }}
                >
                  {position.name}
                </span>
              </span>
            ))}
          </div>,
          document.body,
        )}
    </>
  )
}
