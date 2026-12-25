import type { HotkeyPlatform } from '@tanstack/react-hotkeys'

export function getHotkeyPlatform(userAgent: string | null): HotkeyPlatform | null {
  if (!userAgent) return null
  if (/Macintosh|iPhone|iPad|iPod/.test(userAgent)) return 'mac'
  if (userAgent.includes('Windows')) return 'windows'
  // Hotkeys uses the Linux modifier layout for other non-Apple platforms too.
  return /Linux|Android|CrOS|X11/.test(userAgent) ? 'linux' : null
}
