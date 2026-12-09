import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Spinner, SpinnerIcon } from '../index'

function resolveTokenColor(token: string) {
  const probe = document.createElement('div')
  probe.style.color = `var(${token})`
  document.body.append(probe)
  const resolved = getComputedStyle(probe).color
  probe.remove()
  return resolved
}

describe('Spinner', () => {
  it('exposes an indeterminate progressbar with aria-label', async () => {
    const screen = await render(<Spinner aria-label="Loading agent details" />)

    const progress = screen.getByRole('progressbar', { name: 'Loading agent details' })
    await expect.element(progress).toBeVisible()
    await expect.element(progress).not.toHaveAttribute('aria-valuenow')
    await expect.element(progress).not.toHaveAttribute('aria-valuetext')
  })

  it('associates a visible label through aria-labelledby', async () => {
    const screen = await render(
      <div className="flex items-center gap-2">
        <Spinner aria-labelledby="spinner-label" />
        <span id="spinner-label">Loading files</span>
      </div>,
    )

    await expect.element(screen.getByRole('progressbar', { name: 'Loading files' })).toBeVisible()
  })

  it('renders SpinnerIcon decoratively without exposing a progressbar role', async () => {
    const screen = await render(
      <button type="button" disabled aria-label="Loading audio">
        <SpinnerIcon />
      </button>,
    )

    await expect.element(screen.getByRole('button', { name: 'Loading audio' })).toBeDisabled()
    await expect.element(screen.getByRole('progressbar')).not.toBeInTheDocument()
  })

  it('adapts its default color to the active theme accent token and supports className color overrides', async () => {
    const previousTheme = document.documentElement.getAttribute('data-theme')
    const colorsByTheme: Record<'light' | 'dark', string> = { light: '', dark: '' }

    try {
      const screen = await render(
        <div>
          <Spinner aria-label="Loading theme preview" />
          <Spinner aria-label="Loading custom color" className="text-text-primary" />
          <button type="button" aria-label="Loading icon">
            <SpinnerIcon />
          </button>
          <button type="button" aria-label="Loading custom icon">
            <SpinnerIcon className="text-text-primary" />
          </button>
        </div>,
      )

      const spinner = screen.getByRole('progressbar', { name: 'Loading theme preview' }).element()
      const spinnerSvg = spinner.querySelector('svg')!
      const customSpinner = screen
        .getByRole('progressbar', { name: 'Loading custom color' })
        .element()
      const customSpinnerSvg = customSpinner.querySelector('svg')!
      const iconSvg = screen
        .getByRole('button', { name: 'Loading icon' })
        .element()
        .querySelector('svg')!
      const customIconSvg = screen
        .getByRole('button', { name: 'Loading custom icon' })
        .element()
        .querySelector('svg')!

      for (const theme of ['light', 'dark'] as const) {
        document.documentElement.setAttribute('data-theme', theme)

        const expectedAccent = resolveTokenColor('--color-text-accent')
        const expectedPrimary = resolveTokenColor('--color-text-primary')
        colorsByTheme[theme] = getComputedStyle(spinnerSvg).color

        expect(getComputedStyle(spinner).color).toBe(expectedAccent)
        expect(getComputedStyle(spinnerSvg).color).toBe(expectedAccent)
        expect(getComputedStyle(iconSvg).color).toBe(expectedAccent)
        expect(getComputedStyle(customSpinner).color).toBe(expectedPrimary)
        expect(getComputedStyle(customSpinnerSvg).color).toBe(expectedPrimary)
        expect(getComputedStyle(customIconSvg).color).toBe(expectedPrimary)
      }

      expect(colorsByTheme.light).not.toBe(colorsByTheme.dark)
    } finally {
      if (previousTheme === null) {
        document.documentElement.removeAttribute('data-theme')
      } else {
        document.documentElement.setAttribute('data-theme', previousTheme)
      }
    }
  })

  describe('accessibility', () => {
    it('has no axe violations across sizes, labelledby, and decorative icon in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex items-center gap-4">
          <Spinner size="small" aria-label="Loading small preview" />
          <Spinner size="medium" aria-label="Loading medium preview" />
          <Spinner size="large" aria-label="Loading large preview" />
          <div className="flex items-center gap-2">
            <Spinner aria-labelledby="spinner-a11y-label" />
            <span id="spinner-a11y-label">Loading files</span>
          </div>
          <button type="button" disabled aria-label="Loading audio">
            <SpinnerIcon />
          </button>
        </div>
      ))
    })
  })
})
