import type { PopoverChangeEventDetails, PopoverHandle } from '@langgenius/dify-ui/popover'
import type { AgentOutputTypeOptionValue } from './utils'
import { createPopoverHandle } from '@langgenius/dify-ui/popover'
import { createContext, useCallback, useRef, useState } from 'react'

export type AgentOutputEditTarget = {
  name: string
  outputType: AgentOutputTypeOptionValue
}

export const AgentOutputEditPopoverContext = createContext<{
  handle: PopoverHandle<AgentOutputEditTarget>
  onTriggerDetach: (trigger: HTMLElement) => void
  reservedNames?: ReadonlySet<string>
} | null>(null)

export function useAgentOutputEditPopover() {
  const [handle] = useState(() => createPopoverHandle<AgentOutputEditTarget>())
  const [session, setSession] = useState(0)
  const activeTriggerRef = useRef<Element>(null)

  const onOpenChange = useCallback((open: boolean, { trigger }: PopoverChangeEventDetails) => {
    activeTriggerRef.current = open ? (trigger ?? null) : null
    if (open) setSession((current) => current + 1)
  }, [])

  const onTriggerDetach = useCallback(
    (trigger: HTMLElement) => {
      if (activeTriggerRef.current !== trigger) return

      activeTriggerRef.current = null
      handle.close()
    },
    [handle],
  )

  return { handle, session, onOpenChange, onTriggerDetach }
}
