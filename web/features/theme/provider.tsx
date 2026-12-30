import type { ThemeProviderProps as NextThemesProviderProps } from 'next-themes'
import type { ThemePreference } from './theme'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { ThemeProvider as NextThemesProvider } from 'next-themes'

type ThemeProviderProps = Pick<NextThemesProviderProps, 'children' | 'nonce'> & {
  defaultPreference?: ThemePreference
  preferenceOverride?: ThemePreference
}

export function ThemeProvider({
  children,
  nonce,
  defaultPreference = 'system',
  preferenceOverride,
}: ThemeProviderProps) {
  const prefersDark = useMediaQuery('(prefers-color-scheme: dark)', {})
  const systemTheme = prefersDark ? 'dark' : 'light'
  return (
    <NextThemesProvider
      attribute="data-theme"
      defaultTheme={defaultPreference}
      forcedTheme={preferenceOverride === 'system' ? systemTheme : preferenceOverride}
      enableSystem
      disableTransitionOnChange
      nonce={nonce}
    >
      {children}
    </NextThemesProvider>
  )
}
