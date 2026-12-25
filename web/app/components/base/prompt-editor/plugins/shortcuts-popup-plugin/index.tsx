import type { HotkeyChord } from '@tanstack/react-hotkeys'
import type { LexicalCommand } from 'lexical'
import type { CSSProperties } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { matchesKeyboardEvent } from '@tanstack/react-hotkeys'
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'

export const SHORTCUTS_EMPTY_CONTENT = 'shortcuts_empty_content'
export type ShortcutPopupInsertHandler = <Payload>(
  command: LexicalCommand<Payload>,
  params: Payload,
) => void

type ShortcutPopupPluginProps = {
  hotkey?: HotkeyChord
  children?:
    | React.ReactNode
    | ((close: () => void, onInsert: ShortcutPopupInsertHandler) => React.ReactNode)
  className?: string
  container?: Element | null
  onOpen?: () => void
  onClose?: () => void
}

const VIEWPORT_PADDING = 8
const PANEL_GAP = 4
const POPUP_MAX_WIDTH = 400

type FixedPlacementState = {
  right: number
  top: number
  availableWidth: number
  availableHeight: number
}

function getWorkflowPanelAdjacentPlacement(): FixedPlacementState {
  const rightPanel = document.querySelector<HTMLElement>('[data-workflow-right-panel]')
  const rightPanelRect = rightPanel?.getBoundingClientRect()
  const rightBoundary =
    rightPanelRect && rightPanelRect.left > 0 ? rightPanelRect.left : window.innerWidth
  const topBoundary = rightPanelRect?.top ?? 56
  const bottomBoundary = window.innerHeight - VIEWPORT_PADDING
  const availableWidth = Math.max(0, rightBoundary - VIEWPORT_PADDING * 2)
  const availableHeight = Math.max(0, bottomBoundary - topBoundary)

  return {
    right: Math.max(VIEWPORT_PADDING, window.innerWidth - rightBoundary + PANEL_GAP),
    top: topBoundary + availableHeight / 2,
    availableWidth,
    availableHeight,
  }
}

function getWorkflowPanelAdjacentPlacementSnapshot() {
  const placement = getWorkflowPanelAdjacentPlacement()
  return [placement.right, placement.top, placement.availableWidth, placement.availableHeight].join(
    '|',
  )
}

function parseWorkflowPanelAdjacentPlacement(snapshot: string): FixedPlacementState {
  const [right = '0', top = '0', availableWidth = '0', availableHeight = '0'] = snapshot.split('|')
  return {
    right: Number(right),
    top: Number(top),
    availableWidth: Number(availableWidth),
    availableHeight: Number(availableHeight),
  }
}

function subscribeWorkflowPanelAdjacentPlacement(callback: () => void) {
  window.addEventListener('resize', callback)

  const rightPanel = document.querySelector('[data-workflow-right-panel]')
  const resizeObserver =
    rightPanel && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(callback) : null
  if (rightPanel) resizeObserver?.observe(rightPanel)

  return () => {
    window.removeEventListener('resize', callback)
    resizeObserver?.disconnect()
  }
}

export default function ShortcutsPopupPlugin({
  hotkey = 'Mod+/',
  children,
  className,
  container,
  onOpen,
  onClose,
}: ShortcutPopupPluginProps): React.ReactPortal | null {
  const [editor] = useLexicalComposerContext()
  const [open, setOpen] = useState(false)
  const workflowPanelAdjacentPlacementSnapshot = useSyncExternalStore(
    subscribeWorkflowPanelAdjacentPlacement,
    getWorkflowPanelAdjacentPlacementSnapshot,
  )
  const portalRef = useRef<HTMLDivElement | null>(null)

  const containerEl = container ?? document.body
  const useContainer = containerEl !== document.body

  const isEditorFocused = useCallback(() => {
    const root = editor.getRootElement()
    /* v8 ignore next 2 -- root can be null during Lexical mount/unmount transitions before DOM root attachment. @preserve */
    if (!root) return false
    return root.contains(document.activeElement)
  }, [editor])

  const openPortal = useCallback(() => {
    setOpen(true)
    onOpen?.()
  }, [onOpen])

  const closePortal = useCallback(() => {
    setOpen(false)
    onClose?.()
  }, [onClose])

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.repeat) return
      if (!isEditorFocused()) return

      if (open && event.key === 'Escape') {
        event.stopPropagation()
        event.preventDefault()
        closePortal()
        return
      }

      if (matchesKeyboardEvent(event, hotkey)) {
        event.preventDefault()
        event.stopPropagation()
        openPortal()
      }
    }

    let currentRoot: HTMLElement | null = null
    const unregister = editor.registerRootListener((root, previousRoot) => {
      previousRoot?.removeEventListener('keydown', handleKeyDown, true)
      currentRoot = root
      currentRoot?.addEventListener('keydown', handleKeyDown, true)
    })
    return () => {
      unregister()
      currentRoot?.removeEventListener('keydown', handleKeyDown, true)
    }
  }, [editor, hotkey, open, isEditorFocused, openPortal, closePortal])

  useEffect(() => {
    if (!open) return

    const onMouseDown = (e: MouseEvent) => {
      /* v8 ignore next 2 -- outside-click listener can race with ref cleanup during close/unmount; null-ref path is a safety guard. @preserve */
      if (!portalRef.current) return
      const target = e.target as HTMLElement | null
      if (target?.closest('[data-base-ui-portal]')) return
      if (!portalRef.current.contains(e.target as Node)) closePortal()
    }
    document.addEventListener('mousedown', onMouseDown, false)
    return () => document.removeEventListener('mousedown', onMouseDown, false)
  }, [open, closePortal])

  const handleInsert = useCallback(
    <Payload,>(command: LexicalCommand<Payload>, params: Payload) => {
      editor.dispatchCommand(command, params)
      closePortal()
    },
    [editor, closePortal],
  )

  if (!open) return null

  const fixedPlacementState = parseWorkflowPanelAdjacentPlacement(
    workflowPanelAdjacentPlacementSnapshot,
  )
  const fixedPanelAdjacentStyles = {
    position: 'fixed',
    right: fixedPlacementState.right,
    top: fixedPlacementState.top,
    transform: 'translateY(-50%)',
    // Inside an app container it must clear sibling content; at body level DOM order stacks it.
    zIndex: useContainer ? 50 : undefined,
    overflow: 'visible',
    visibility: 'visible',
    '--shortcut-popup-max-width': `${Math.min(POPUP_MAX_WIDTH, fixedPlacementState.availableWidth)}px`,
    '--shortcut-popup-max-height': `${fixedPlacementState.availableHeight}px`,
  } as CSSProperties

  return createPortal(
    // oxlint-disable-next-line jsx-a11y/no-static-element-interactions -- The popup delegates Escape dismissal after its nested widgets handle the event.
    <div
      data-testid="shortcuts-popup"
      onKeyDown={(event) => {
        if (event.defaultPrevented || event.nativeEvent.isComposing || event.key !== 'Escape')
          return
        event.preventDefault()
        event.stopPropagation()
        closePortal()
        editor.focus()
      }}
      ref={portalRef}
      className={cn('fixed rounded-xl bg-components-panel-bg-blur shadow-lg', className)}
      style={fixedPanelAdjacentStyles}
    >
      <div className="max-h-(--shortcut-popup-max-height) max-w-(--shortcut-popup-max-width) overflow-hidden rounded-xl">
        {typeof children === 'function'
          ? children(closePortal, handleInsert)
          : (children ?? SHORTCUTS_EMPTY_CONTENT)}
      </div>
    </div>,
    containerEl,
  )
}
