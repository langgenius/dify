import type { ReactNode } from 'react'
import type { ResolvedTheme, ThemePreference } from './theme'
import { useMediaQuery } from '@langgenius/dify-ui/use-media-query'
import { useLocalStorage } from 'foxact/use-local-storage'
import { use, useEffect, useMemo } from 'react'
import { ThemeContext } from './context'
import { isThemePreference } from './theme'

const THEME_STORAGE_KEY = 'theme'

type ThemeProviderProps = {
  children?: ReactNode
  nonce?: string
  defaultPreference?: ThemePreference
}

function ThemeProviderInner({ children, nonce, defaultPreference = 'system' }: ThemeProviderProps) {
  // Pass `undefined` as serverValue so foxact does not persist `defaultPreference` to localStorage on mount.
  const [storedPreference, setStoredPreference] = useLocalStorage<string>(
    THEME_STORAGE_KEY,
    undefined,
    { raw: true },
  )
  const prefersDark = useMediaQuery('(prefers-color-scheme: dark)', {})
  const preference: ThemePreference = isThemePreference(storedPreference)
    ? storedPreference
    : defaultPreference
  const resolvedTheme: ResolvedTheme =
    preference === 'system' ? (prefersDark ? 'dark' : 'light') : preference

  useEffect(() => {
    const root = document.documentElement
    const themeChanged = root.getAttribute('data-theme') !== resolvedTheme
    let style: HTMLStyleElement | undefined
    let frameId: number | undefined

    if (themeChanged) {
      style = document.createElement('style')
      if (nonce) style.setAttribute('nonce', nonce)
      style.appendChild(
        document.createTextNode(
          '*,*::before,*::after{-webkit-transition:none!important;-moz-transition:none!important;-o-transition:none!important;-ms-transition:none!important;transition:none!important}',
        ),
      )
      document.head.appendChild(style)
    }

    root.setAttribute('data-theme', resolvedTheme)
    root.style.colorScheme = resolvedTheme

    if (style) {
      window.getComputedStyle(document.body)
      frameId = window.requestAnimationFrame(() => {
        style?.remove()
      })
    }

    return () => {
      if (frameId !== undefined) window.cancelAnimationFrame(frameId)
      style?.remove()
    }
  }, [nonce, resolvedTheme])

  const value = useMemo(
    () => ({
      preference,
      resolvedTheme,
      setPreference: (nextPreference: ThemePreference) => setStoredPreference(nextPreference),
    }),
    [preference, resolvedTheme, setStoredPreference],
  )

  return <ThemeContext value={value}>{children}</ThemeContext>
}

export function ThemeProvider(props: ThemeProviderProps) {
  const existingContext = use(ThemeContext)
  if (existingContext) return props.children
  return <ThemeProviderInner {...props} />
}
