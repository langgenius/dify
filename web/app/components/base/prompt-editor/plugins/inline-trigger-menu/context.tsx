import type { RefObject } from 'react'
import type { PromptEditorMenuAria } from './types'
import type { InlineTriggerMenuController } from './use-inline-trigger-menu'
import { createContext, use, useEffect } from 'react'

type PromptEditorMenuAriaContextValue = {
  setMenuAria: (aria: PromptEditorMenuAria) => void
}

export const PromptEditorMenuAriaContext = createContext<PromptEditorMenuAriaContextValue | null>(
  null,
)

export function usePromptEditorMenuAriaSync(aria: PromptEditorMenuAria) {
  const context = use(PromptEditorMenuAriaContext)
  const { controls, activeDescendant, hasPopup } = aria

  useEffect(() => {
    if (!context) return
    context.setMenuAria({ controls, activeDescendant, hasPopup })
  }, [context, controls, activeDescendant, hasPopup])

  useEffect(() => {
    if (!context) return
    return () => context.setMenuAria({})
  }, [context])
}

export type InlineTriggerMenuContextValue = InlineTriggerMenuController & {
  popupRef: RefObject<HTMLDivElement | null>
  isInsideMenu: (target: Node) => boolean
  ignoreOutsideRefs?: ReadonlyArray<RefObject<HTMLElement | null>>
}

export const InlineTriggerMenuContext = createContext<InlineTriggerMenuContextValue | null>(null)

export function useInlineTriggerMenuContext(): InlineTriggerMenuContextValue {
  const context = use(InlineTriggerMenuContext)
  if (!context)
    throw new Error('InlineTriggerMenu parts must be rendered inside <InlineTriggerMenuRoot>')
  return context
}
