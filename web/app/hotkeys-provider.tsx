import type { ReactNode } from 'react'
import { HotkeysProvider as TanStackHotkeysProvider } from '@tanstack/react-hotkeys'
import { getPlatformFromUserAgent } from './shortcut-platform'

export function HotkeysProvider({
  children,
  userAgent,
}: {
  children: ReactNode
  userAgent: string | null
}) {
  const platform = getPlatformFromUserAgent(userAgent)

  return (
    <TanStackHotkeysProvider defaultOptions={platform ? { platform } : undefined}>
      {children}
    </TanStackHotkeysProvider>
  )
}
