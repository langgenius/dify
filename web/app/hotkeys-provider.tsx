import type { ReactNode } from 'react'
import { HotkeysProvider as TanStackHotkeysProvider } from '@tanstack/react-hotkeys'
import { getHotkeyPlatform } from './hotkey-platform'

export function HotkeysProvider({
  children,
  userAgent,
}: {
  children: ReactNode
  userAgent: string | null
}) {
  const platform = getHotkeyPlatform(userAgent)

  return (
    <TanStackHotkeysProvider defaultOptions={platform ? { platform } : undefined}>
      {children}
    </TanStackHotkeysProvider>
  )
}
