'use client'
import { createContext, use } from 'react'

type MCPToolAvailabilityContextValue = {
  versionSupported?: boolean
}

export const MCPToolAvailabilityContext = createContext<
  MCPToolAvailabilityContextValue | undefined
>(undefined)

type MCPToolAvailability = {
  allowed: boolean
  versionSupported?: boolean
}

export const useMCPToolAvailability = (): MCPToolAvailability => {
  const context = use(MCPToolAvailabilityContext)
  if (context === undefined) return { allowed: true }

  const { versionSupported } = context
  return {
    allowed: versionSupported === true,
    versionSupported,
  }
}
