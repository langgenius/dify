'use client'
import type { ReactNode } from 'react'
import { MCPToolAvailabilityContext } from './use-mcp-tool-availability'

export const MCPToolAvailabilityProvider = ({
  versionSupported,
  children,
}: {
  versionSupported?: boolean
  children: ReactNode
}) => (
  <MCPToolAvailabilityContext value={{ versionSupported }}>{children}</MCPToolAvailabilityContext>
)
