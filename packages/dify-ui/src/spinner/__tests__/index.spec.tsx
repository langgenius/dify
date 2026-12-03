import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../internal/a11y-test'
import { Spinner, SpinnerIcon } from '../index'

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
