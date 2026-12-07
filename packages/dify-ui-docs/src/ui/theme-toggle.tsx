import { iconButtonVariants } from '@langgenius/dify-ui/icon-button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import * as React from 'react'

const themeStorageKey = 'dify-ui-docs-theme'

const themeScript = `(() => {
  const root = document.documentElement
  root.dataset.platform = /mac|iphone|ipad/i.test(navigator.userAgentData?.platform || navigator.platform) ? 'mac' : 'other'
  let stored = null
  try { stored = localStorage.getItem('${themeStorageKey}') } catch {}
  const theme = stored === 'light' || stored === 'dark' ? stored : matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  root.dataset.theme = theme
  root.style.colorScheme = theme
})()`

type Theme = 'light' | 'dark'

const darkQuery = '(prefers-color-scheme: dark)'

function readStoredTheme(): Theme | null {
  try {
    const stored = localStorage.getItem(themeStorageKey)
    return stored === 'light' || stored === 'dark' ? stored : null
  } catch {
    return null
  }
}

function systemTheme(): Theme {
  return matchMedia(darkQuery).matches ? 'dark' : 'light'
}

function applyTheme(theme: Theme) {
  const root = document.documentElement
  if (root.dataset.theme === theme) return
  root.dataset.themeSwitching = ''
  root.dataset.theme = theme
  root.style.colorScheme = theme
  requestAnimationFrame(() => {
    requestAnimationFrame(() => delete root.dataset.themeSwitching)
  })
}

function toggleTheme() {
  const target: Theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
  try {
    if (target === systemTheme()) localStorage.removeItem(themeStorageKey)
    else localStorage.setItem(themeStorageKey, target)
  } catch {}
  applyTheme(target)
}

function useThemeSync() {
  React.useEffect(() => {
    const query = matchMedia(darkQuery)
    const sync = () => applyTheme(readStoredTheme() ?? systemTheme())
    const onStorage = (event: StorageEvent) => {
      if (event.key === null || event.key === themeStorageKey) sync()
    }
    query.addEventListener('change', sync)
    window.addEventListener('storage', onStorage)
    return () => {
      query.removeEventListener('change', sync)
      window.removeEventListener('storage', onStorage)
    }
  }, [])
}

function ThemeToggle() {
  useThemeSync()
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            className={iconButtonVariants({ size: 'lg' })}
            onClick={toggleTheme}
          />
        }
      >
        <span aria-hidden="true" className="i-ri-moon-line size-5 dark:hidden" />
        <span aria-hidden="true" className="i-ri-sun-line hidden size-5 dark:block" />
        <span className="sr-only dark:hidden">Switch to dark theme</span>
        <span className="hidden dark:sr-only dark:inline">Switch to light theme</span>
      </TooltipTrigger>
      <TooltipContent>
        <span className="dark:hidden">Dark theme</span>
        <span className="hidden dark:inline">Light theme</span>
      </TooltipContent>
    </Tooltip>
  )
}

export { themeScript, ThemeToggle, toggleTheme }
