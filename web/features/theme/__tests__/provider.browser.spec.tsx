import { render } from 'vitest-browser-react'
import { useResolvedTheme, useThemePreference } from '../hooks'
import { ThemeProvider } from '../provider'

function ThemeProbe() {
  const { preference, setPreference } = useThemePreference()
  const resolvedTheme = useResolvedTheme()

  return (
    <div>
      <output aria-label="preference">{preference}</output>
      <output aria-label="resolved-theme">{resolvedTheme}</output>
      <button type="button" onClick={() => setPreference('light')}>
        Use light
      </button>
    </div>
  )
}

beforeEach(() => {
  localStorage.removeItem('theme')
  onTestFinished(() => {
    localStorage.removeItem('theme')
    document.documentElement.dataset.theme = 'light'
    document.documentElement.style.colorScheme = ''
  })
})

it('does not write defaultPreference to localStorage on mount so a later provider keeps its own default', async () => {
  const first = await render(
    <ThemeProvider>
      <ThemeProbe />
    </ThemeProvider>,
  )
  await expect.element(first.getByLabelText('preference')).toHaveTextContent('system')
  expect(localStorage.getItem('theme')).toBeNull()
  await first.unmount()

  const second = await render(
    <ThemeProvider defaultPreference="dark">
      <ThemeProbe />
    </ThemeProvider>,
  )
  await expect.element(second.getByLabelText('preference')).toHaveTextContent('dark')
  await expect.element(second.getByLabelText('resolved-theme')).toHaveTextContent('dark')
  await expect.poll(() => document.documentElement.dataset.theme).toBe('dark')
  expect(localStorage.getItem('theme')).toBeNull()
})

it('persists the preference to localStorage only after setPreference is called', async () => {
  const first = await render(
    <ThemeProvider defaultPreference="dark">
      <ThemeProbe />
    </ThemeProvider>,
  )
  expect(localStorage.getItem('theme')).toBeNull()

  await first.getByRole('button', { name: 'Use light' }).click()
  await expect.element(first.getByLabelText('preference')).toHaveTextContent('light')
  await expect.element(first.getByLabelText('resolved-theme')).toHaveTextContent('light')
  expect(localStorage.getItem('theme')).toBe('light')
  await first.unmount()

  const second = await render(
    <ThemeProvider defaultPreference="dark">
      <ThemeProbe />
    </ThemeProvider>,
  )
  await expect.element(second.getByLabelText('preference')).toHaveTextContent('light')
  await expect.element(second.getByLabelText('resolved-theme')).toHaveTextContent('light')
  await expect.poll(() => document.documentElement.dataset.theme).toBe('light')
})
