import type {
  PopoverChangeEventDetails,
  PopoverPopupProps,
  PopoverPositionerProps,
} from '@langgenius/dify-ui/popover'
import type { AriaAttributes, FocusEvent, MouseEvent, ReactNode, RefObject } from 'react'
import type { InlineTriggerRule, InlineTriggerSession } from './types'
import {
  Popover,
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
} from '@langgenius/dify-ui/popover'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { useMemo, useRef } from 'react'
import {
  InlineTriggerMenuContext,
  useInlineTriggerMenuContext,
  usePromptEditorMenuAriaSync,
} from './context'
import { useInlineTriggerMenu } from './use-inline-trigger-menu'

const DEFAULT_COLLISION_AVOIDANCE = {
  side: 'flip',
  align: 'shift',
  fallbackAxisSide: 'none',
} as const satisfies PopoverPositionerProps['collisionAvoidance']

type InlineTriggerMenuRootProps = {
  triggers: readonly InlineTriggerRule[]
  enabled?: boolean
  ignoreEntityBoundary?: boolean
  /** Additional predicate matching nodes owned by nested child popups. */
  isInsideMenu?: (target: Node) => boolean
  /** External elements (for example a toolbar button) whose presses should not dismiss the menu. */
  ignoreOutsideRefs?: ReadonlyArray<RefObject<HTMLElement | null>>
  onSessionChange?: (session: InlineTriggerSession | null) => void
  children: ReactNode
}

/**
 * Compound root owning an inline Lexical trigger session, dismissal signature, atomic replacement,
 * IME guard, scroll-out-of-view dismissal, and shared popup containment boundary.
 */
export function InlineTriggerMenuRoot({
  triggers,
  enabled = true,
  ignoreEntityBoundary = false,
  isInsideMenu,
  ignoreOutsideRefs,
  onSessionChange,
  children,
}: InlineTriggerMenuRootProps) {
  const popupRef = useRef<HTMLDivElement | null>(null)
  const checkInsideMenu = (target: Node) => {
    if (popupRef.current?.contains(target)) return true
    return Boolean(isInsideMenu?.(target))
  }

  const {
    session,
    sessionRef,
    isComposingEvent,
    dismiss,
    clearSession,
    openImperatively,
    replaceMatch,
  } = useInlineTriggerMenu({
    triggers,
    enabled,
    ignoreEntityBoundary,
    isInsideMenu: checkInsideMenu,
    onSessionChange,
  })

  const contextValue = useMemo(
    () => ({
      session,
      sessionRef,
      isComposingEvent,
      dismiss,
      clearSession,
      openImperatively,
      replaceMatch,
      popupRef,
      isInsideMenu: (target: Node) =>
        Boolean(popupRef.current?.contains(target) || isInsideMenu?.(target)),
      ignoreOutsideRefs,
    }),
    [
      clearSession,
      dismiss,
      ignoreOutsideRefs,
      isComposingEvent,
      isInsideMenu,
      openImperatively,
      replaceMatch,
      session,
      sessionRef,
    ],
  )

  return <InlineTriggerMenuContext value={contextValue}>{children}</InlineTriggerMenuContext>
}

type InlineTriggerMenuPopupProps = {
  /** Override open condition (for example hiding when the consumer has no renderable sections). */
  open?: boolean
  id?: string
  role?: PopoverPopupProps['role']
  'aria-label'?: string
  /** Synced declaratively to the owning PromptEditor's `aria-controls` while open. */
  ariaControlsId?: string
  /** Synced declaratively to the owning PromptEditor's `aria-activedescendant` while open. */
  activeDescendantId?: string
  /** Synced declaratively to the owning PromptEditor's `aria-haspopup` while open. */
  ariaHasPopup?: AriaAttributes['aria-haspopup']
  side?: PopoverPositionerProps['side']
  align?: PopoverPositionerProps['align']
  sideOffset?: PopoverPositionerProps['sideOffset']
  collisionPadding?: PopoverPositionerProps['collisionPadding']
  initialFocus?: PopoverPopupProps['initialFocus']
  finalFocus?: PopoverPopupProps['finalFocus']
  /** Keep focus in the Lexical editor when clicking menu controls. Defaults to true. */
  keepEditorFocus?: boolean
  className?: string
  onDismiss?: (reason: PopoverChangeEventDetails['reason']) => void
  children: ReactNode
}

/**
 * Floating Popover surface tethered to the active trigger's virtual DOM Range anchor via Base UI
 * Popover. Delegates portal, collision avoidance, and light-dismiss to `@langgenius/dify-ui/popover`.
 */
export function InlineTriggerMenuPopup({
  open: openProp,
  id,
  role,
  'aria-label': ariaLabel,
  ariaControlsId,
  activeDescendantId,
  ariaHasPopup,
  side = 'bottom',
  align = 'start',
  sideOffset = 4,
  collisionPadding = 8,
  initialFocus = false,
  finalFocus,
  keepEditorFocus = true,
  className,
  onDismiss,
  children,
}: InlineTriggerMenuPopupProps) {
  const [editor] = useLexicalComposerContext()
  const { session, isComposingEvent, dismiss, popupRef, isInsideMenu, ignoreOutsideRefs } =
    useInlineTriggerMenuContext()
  const isOpen = openProp ?? Boolean(session)
  const returnFocusToEditorOnCloseRef = useRef(false)

  usePromptEditorMenuAriaSync({
    controls: isOpen ? ariaControlsId : undefined,
    activeDescendant: isOpen ? activeDescendantId : undefined,
    hasPopup: isOpen ? ariaHasPopup : undefined,
  })

  const handleOpenChange = (nextOpen: boolean, details: PopoverChangeEventDetails) => {
    if (nextOpen) return

    const root = editor.getRootElement()

    if (details.reason === 'escape-key' && isComposingEvent(details.event)) {
      details.cancel()
      return
    }

    if (details.reason === 'focus-out') {
      const event = details.event
      const relatedTarget =
        event instanceof FocusEvent ? (event.relatedTarget as Node | null) : null
      if (
        relatedTarget &&
        (isInsideMenu(relatedTarget) ||
          ignoreOutsideRefs?.some((ref) => ref.current?.contains(relatedTarget)))
      ) {
        details.cancel()
        return
      }
      if (keepEditorFocus) {
        const active = root?.ownerDocument.activeElement ?? null
        if (
          (relatedTarget && root?.contains(relatedTarget)) ||
          (!relatedTarget && active && root?.contains(active))
        ) {
          details.cancel()
          return
        }
      }
      returnFocusToEditorOnCloseRef.current = false
      if (onDismiss) onDismiss(details.reason)
      else dismiss()
      return
    }

    if (
      details.reason === 'outside-press' &&
      details.event instanceof Event &&
      details.event.target instanceof Node
    ) {
      const target = details.event.target
      if (
        root?.contains(target) ||
        isInsideMenu(target) ||
        ignoreOutsideRefs?.some((ref) => ref.current?.contains(target))
      ) {
        details.cancel()
        return
      }
    }

    returnFocusToEditorOnCloseRef.current = details.reason === 'escape-key'
    if (onDismiss) onDismiss(details.reason)
    else dismiss()
  }

  const handleMouseDown = (event: MouseEvent<HTMLDivElement>) => {
    if (keepEditorFocus) event.preventDefault()
  }

  // Matches Base UI ComboboxPopup: if focus lands on the presentation wrapper while editor-focused
  // mode is active, bounce focus cleanly back to the editor instead of stranding it in the popup.
  const handlePopupFocus = (event: FocusEvent<HTMLDivElement>) => {
    if (keepEditorFocus && event.target === event.currentTarget) editor.getRootElement()?.focus()
  }

  const resolvedFinalFocus: PopoverPopupProps['finalFocus'] =
    finalFocus !== undefined
      ? finalFocus
      : () => {
          const shouldReturn = returnFocusToEditorOnCloseRef.current
          returnFocusToEditorOnCloseRef.current = false
          return shouldReturn ? editor.getRootElement() : false
        }

  return (
    <Popover open={isOpen} modal={false} onOpenChange={handleOpenChange}>
      <PopoverPortal>
        <PopoverPositioner
          anchor={session?.anchor ?? null}
          side={side}
          align={align}
          sideOffset={sideOffset}
          collisionPadding={collisionPadding}
          collisionAvoidance={DEFAULT_COLLISION_AVOIDANCE}
        >
          <PopoverPopup
            ref={popupRef}
            id={id}
            role={role}
            aria-label={ariaLabel}
            {...(role === 'presentation' ? { tabIndex: undefined } : undefined)}
            initialFocus={initialFocus}
            finalFocus={resolvedFinalFocus}
            className={className}
            onMouseDown={handleMouseDown}
            onFocus={handlePopupFocus}
          >
            {children}
          </PopoverPopup>
        </PopoverPositioner>
      </PopoverPortal>
    </Popover>
  )
}
