import type { PopoverHandle } from '@langgenius/dify-ui/popover'
import type { AgentOutputTypeOptionValue } from './utils'
import { createContext } from 'react'

export type AgentOutputEditTarget = {
  name: string
  outputType: AgentOutputTypeOptionValue
}

export const AgentOutputEditPopoverContext = createContext<{
  handle: PopoverHandle<AgentOutputEditTarget>
  readOnly?: boolean
  reservedNames?: ReadonlySet<string>
} | null>(null)
