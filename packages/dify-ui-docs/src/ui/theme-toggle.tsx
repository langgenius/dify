import { Button } from '@langgenius/dify-ui/button'

const themeStorageKey = 'dify-ui-docs-theme'

const themeScript = `(() => {
  const root = document.documentElement
  const query = matchMedia('(prefers-color-scheme: dark)')
  let stored = null
  try { stored = localStorage.getItem('${themeStorageKey}') } catch {}
  const apply = () => {
    const theme = stored === 'light' || stored === 'dark' ? stored : query.matches ? 'dark' : 'light'
    root.dataset.theme = theme
    root.style.colorScheme = theme
  }
  apply()
  query.addEventListener('change', () => {
    try { stored = localStorage.getItem('${themeStorageKey}') } catch {}
    apply()
  })
})()`

function toggleTheme() {
  const root = document.documentElement
  const system = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  const target = root.dataset.theme === 'dark' ? 'light' : 'dark'
  try {
    if (target === system) localStorage.removeItem(themeStorageKey)
    else localStorage.setItem(themeStorageKey, target)
  } catch {}
  root.dataset.theme = target
  root.style.colorScheme = target
}

function ThemeToggle() {
  return (
    <Button variant="ghost" size="small" onClick={toggleTheme}>
      <span aria-hidden="true" className="i-ri-moon-line size-3.5 dark:hidden" />
      <span aria-hidden="true" className="i-ri-sun-line hidden size-3.5 dark:block" />
      <span className="dark:hidden">Switch to dark theme</span>
      <span className="hidden dark:inline">Switch to light theme</span>
    </Button>
  )
}

export { themeScript, ThemeToggle }
