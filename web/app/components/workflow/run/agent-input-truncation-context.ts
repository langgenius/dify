import { createContext } from 'react'

export const AgentInputTruncationContext = createContext<
  ((nodeId: string) => string | undefined) | undefined
>(undefined)
