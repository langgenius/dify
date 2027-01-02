import type { RefObject } from 'react'
import { createContext } from 'react'

export const PointAndTalkToolbarContext = createContext<{
  triggerRef: RefObject<HTMLButtonElement | null>
  active: boolean
  disabled: boolean
  open: () => void
} | null>(null)
