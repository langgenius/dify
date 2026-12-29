import type { HotkeyPlatform } from '@tanstack/react-hotkeys'
import type { ReactNode } from 'react'
import { HotkeysProvider as TanStackHotkeysProvider } from '@tanstack/react-hotkeys'

export function HotkeysProvider({
  children,
  platform,
}: {
  children: ReactNode
  platform: HotkeyPlatform | null
}) {
  const defaultOptions = platform ? { platform } : undefined

  return (
    <TanStackHotkeysProvider defaultOptions={defaultOptions}>{children}</TanStackHotkeysProvider>
  )
}
