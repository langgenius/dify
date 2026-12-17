import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Separator } from '../index'

describe('Separator', () => {
  it('renders a non-focusable horizontal semantic separator by default', async () => {
    const screen = await render(<Separator />)

    const separator = screen.getByRole('separator')
    await expect.element(separator).toHaveAttribute('aria-orientation', 'horizontal')
    await expect.element(separator).not.toHaveAttribute('tabindex')
  })

  it('omits separator semantics and aria-orientation when decorative', async () => {
    const screen = await render(
      <div>
        <Separator decorative orientation="vertical" className="h-5" />
        <div className="flex items-center gap-3">
          <h3>Section title</h3>
          <Separator decorative variant="gradient" className="min-w-0 flex-1" />
        </div>
      </div>,
    )

    await expect.element(screen.getByRole('heading', { name: 'Section title' })).toBeVisible()
    await expect.element(screen.getByRole('separator')).not.toBeInTheDocument()
    const vertical = screen.container.querySelector('[data-orientation="vertical"]')
    expect(vertical).not.toBeNull()
    expect(vertical).not.toHaveAttribute('aria-orientation')
  })

  it('switches custom native separators between decorative and semantic modes', async () => {
    const screen = await render(<Separator decorative orientation="vertical" render={<hr />} />)

    await expect.element(screen.getByRole('separator')).not.toBeInTheDocument()
    expect(screen.container.querySelector('hr')).not.toHaveAttribute('aria-orientation')

    await screen.rerender(<Separator orientation="vertical" render={<hr />} />)

    await expect
      .element(screen.getByRole('separator'))
      .toHaveAttribute('aria-orientation', 'vertical')

    await screen.rerender(<Separator decorative render={<hr />} />)

    await expect.element(screen.getByRole('separator')).not.toBeInTheDocument()
    expect(screen.container.querySelector('hr')).not.toHaveAttribute('aria-orientation')
  })

  describe('accessibility', () => {
    it('has no axe violations across semantic and decorative orientations in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex w-72 flex-col gap-4">
          <Separator />
          <div className="flex h-6 items-center gap-3">
            <span>Left</span>
            <Separator orientation="vertical" />
            <span>Right</span>
            <Separator decorative orientation="vertical" />
          </div>
          <div className="flex items-center gap-3">
            <h3 className="system-xs-semibold-uppercase text-text-secondary">Section</h3>
            <Separator decorative variant="gradient" className="min-w-0 flex-1" />
          </div>
        </div>
      ))
    })
  })
})
