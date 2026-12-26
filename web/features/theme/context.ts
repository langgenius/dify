import type { ResolvedTheme, ThemePreference } from './theme'
import { createContext, use } from 'react'

export type ThemeContextValue = {
  preference: ThemePreference
  resolvedTheme: ResolvedTheme
  setPreference: (preference: ThemePreference) => void
}

export const ThemeContext = createContext<ThemeContextValue | null>(null)

const fallbackThemeContext: ThemeContextValue = {
  preference: 'system',
  resolvedTheme: 'light',
  setPreference: () => {},
}

export function useThemeContext(): ThemeContextValue {
  return use(ThemeContext) ?? fallbackThemeContext
}
