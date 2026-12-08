import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { IconButton } from '../index'

describe('IconButton', () => {
  it('renders a named native button by default', async () => {
    const screen = await render(
      <IconButton aria-label="Close">
        <span aria-hidden="true" className="i-ri-close-line size-4" />
      </IconButton>,
    )

    await expect
      .element(screen.getByRole('button', { name: 'Close' }))
      .toHaveAttribute('type', 'button')
  })

  it('preserves Base UI render prop composition', async () => {
    const onClick = vi.fn()
    const onRenderedClick = vi.fn()
    let renderedRef: HTMLButtonElement | null = null
    let iconButtonRef: HTMLElement | null = null

    const screen = await render(
      <IconButton
        aria-label="More actions"
        onClick={onClick}
        ref={(element) => {
          iconButtonRef = element
        }}
        render={
          <button
            data-trigger="menu"
            onClick={onRenderedClick}
            ref={(element) => {
              renderedRef = element
            }}
          />
        }
      >
        <span aria-hidden="true" className="i-ri-more-line size-4" />
      </IconButton>,
    )

    const button = screen.getByRole('button', { name: 'More actions' })
    await expect.element(button).toHaveAttribute('data-trigger', 'menu')

    await userEvent.click(button)

    expect(onClick).toHaveBeenCalledOnce()
    expect(onRenderedClick).toHaveBeenCalledOnce()
    expect(iconButtonRef).toBe(button.element())
    expect(renderedRef).toBe(button.element())
  })

  it('preserves Base UI disabled behavior', async () => {
    const onClick = vi.fn()
    const screen = await render(
      <IconButton aria-label="Delete" disabled onClick={onClick}>
        <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
      </IconButton>,
    )

    const button = screen.getByRole('button', { name: 'Delete' })
    await expect.element(button).toBeDisabled()

    const element = button.element()
    if (!(element instanceof HTMLButtonElement))
      throw new TypeError('Expected IconButton to render a button element')
    element.click()
    expect(onClick).not.toHaveBeenCalled()
  })

  describe('accessibility', () => {
    it('has no axe violations across variants, sizes, destructive tone, and disabled state in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex flex-wrap items-center gap-3">
          {(
            [
              'default',
              'primary',
              'secondary',
              'secondary-accent',
              'tertiary',
              'ghost',
              'ghost-accent',
            ] as const
          ).map((variant) => (
            <IconButton key={variant} aria-label={`${variant} icon button`} variant={variant}>
              <span aria-hidden="true" className="i-ri-information-2-line size-4" />
            </IconButton>
          ))}
          {(['xs', 'sm', 'md', 'lg', 'xl'] as const).map((size) => (
            <IconButton key={size} aria-label={`${size} icon button`} size={size}>
              <span aria-hidden="true" className="i-ri-information-2-line size-4" />
            </IconButton>
          ))}
          <IconButton aria-label="Delete" tone="destructive">
            <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
          </IconButton>
          <IconButton aria-label="Disabled action" disabled>
            <span aria-hidden="true" className="i-ri-close-line size-4" />
          </IconButton>
        </div>
      ))
    })
  })
})
