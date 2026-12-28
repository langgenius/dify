import type { ResolvedTheme, ThemePreference } from './theme'
import { useThemeContext } from './context'

type ThemePreferenceState = {
  preference: ThemePreference
  setPreference: (preference: ThemePreference) => void
}

export function useThemePreference(): ThemePreferenceState {
  const { preference, setPreference } = useThemeContext()
  return { preference, setPreference }
}

export function useResolvedTheme(): ResolvedTheme {
  return useThemeContext().resolvedTheme
}
