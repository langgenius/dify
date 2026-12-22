'use client'

import type { HotkeyPlatform } from '@tanstack/react-hotkeys'
import type { ReactNode } from 'react'
import { HotkeysProvider as TanStackHotkeysProvider } from '@tanstack/react-hotkeys'
import { useMemo } from 'react'

export function HotkeysProvider({
  children,
  platform,
}: {
  children: ReactNode
  platform: HotkeyPlatform | null
}) {
  const defaultOptions = useMemo(() => (platform ? { platform } : undefined), [platform])

  return (
    <TanStackHotkeysProvider defaultOptions={defaultOptions}>{children}</TanStackHotkeysProvider>
  )
}
