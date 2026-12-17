import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { IconButton } from '../index'

function resolveTokenColor(token: string) {
  const probe = document.createElement('div')
  probe.style.color = `var(${token})`
  document.body.append(probe)
  const resolved = getComputedStyle(probe).color
  probe.remove()
  return resolved
}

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

  it('allows overriding type on native buttons', async () => {
    const screen = await render(
      <IconButton aria-label="Submit" type="submit">
        <span aria-hidden="true" className="i-ri-check-line size-4" />
      </IconButton>,
    )

    await expect
      .element(screen.getByRole('button', { name: 'Submit' }))
      .toHaveAttribute('type', 'submit')
  })

  it('omits type when rendered as a non-native button', async () => {
    const screen = await render(
      <IconButton aria-label="Close" nativeButton={false} render={<span />}>
        <span aria-hidden="true" className="i-ri-close-line size-4" />
      </IconButton>,
    )

    const button = screen.getByRole('button', { name: 'Close' })
    expect(button.element().tagName).toBe('SPAN')
    await expect.element(button).toHaveAttribute('role', 'button')
    await expect.element(button).not.toHaveAttribute('type')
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

  it.each([
    { name: 'default', props: { variant: 'default' as const } },
    { name: 'ghost', props: { variant: 'ghost' as const } },
    { name: 'ghost-accent', props: { variant: 'ghost-accent' as const } },
    {
      name: 'destructive ghost',
      props: { variant: 'ghost' as const, tone: 'destructive' as const },
    },
  ])('does not apply hover background when disabled ($name)', async ({ props }) => {
    const screen = await render(
      <div className="flex gap-4 p-4">
        <IconButton aria-label="Enabled" {...props}>
          <span aria-hidden="true" className="i-ri-close-line size-4" />
        </IconButton>
        <IconButton aria-label="Disabled" disabled {...props}>
          <span aria-hidden="true" className="i-ri-close-line size-4" />
        </IconButton>
      </div>,
    )

    const enabled = screen.getByRole('button', { name: 'Enabled' })
    const enabledStyle = getComputedStyle(enabled.element())
    const enabledRestingBg = enabledStyle.backgroundColor

    await userEvent.hover(enabled)
    expect(enabled.element().matches(':hover')).toBe(true)
    expect(enabledStyle.backgroundColor).not.toBe(enabledRestingBg)

    const disabled = screen.getByRole('button', { name: 'Disabled' })
    const disabledStyle = getComputedStyle(disabled.element())
    const disabledRestingBg = disabledStyle.backgroundColor

    await userEvent.hover(disabled)
    expect(disabled.element().matches(':hover')).toBe(true)
    expect(disabledStyle.backgroundColor).toBe(disabledRestingBg)
  })

  it('paints the 1px inner contrast separator on focused primary and destructive primary icon buttons', async () => {
    const screen = await render(
      <div className="flex gap-4 p-4">
        <IconButton aria-label="Save" variant="primary">
          <span aria-hidden="true" className="i-ri-check-line size-4" />
        </IconButton>
        <IconButton aria-label="Delete" variant="primary" tone="destructive">
          <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
        </IconButton>
      </div>,
    )

    const accent = resolveTokenColor('--color-state-accent-solid')
    const primaryText = resolveTokenColor('--color-components-button-primary-text')
    const primary = screen.getByRole('button', { name: 'Save' }).element()
    const destructivePrimary = screen.getByRole('button', { name: 'Delete' }).element()
    const destructiveSeparator = 'rgb(254, 242, 242)'

    if (!(destructivePrimary instanceof HTMLButtonElement))
      throw new TypeError('Expected destructive IconButton to render a button element')
    destructivePrimary.style.setProperty(
      '--color-components-button-destructive-primary-text',
      destructiveSeparator,
    )

    const primaryRestingShadow = getComputedStyle(primary).boxShadow
    const destructiveRestingShadow = getComputedStyle(destructivePrimary).boxShadow
    expect(primaryRestingShadow).not.toContain(`${primaryText} 0px 0px 0px 1px inset`)
    expect(destructiveRestingShadow).not.toContain(`${destructiveSeparator} 0px 0px 0px 1px inset`)

    await userEvent.tab()
    expect(primary.matches(':focus-visible')).toBe(true)
    const primaryStyle = getComputedStyle(primary)
    expect(primaryStyle.outlineStyle).toBe('solid')
    expect(primaryStyle.outlineWidth).toBe('2px')
    expect(primaryStyle.outlineOffset).toBe('0px')
    expect(primaryStyle.outlineColor).toBe(accent)
    expect(primaryStyle.boxShadow).not.toBe(primaryRestingShadow)
    expect(primaryStyle.boxShadow).toContain(`${primaryText} 0px 0px 0px 1px inset`)

    await userEvent.tab()
    expect(destructivePrimary.matches(':focus-visible')).toBe(true)
    const destructiveStyle = getComputedStyle(destructivePrimary)
    expect(destructiveStyle.outlineStyle).toBe('solid')
    expect(destructiveStyle.outlineWidth).toBe('2px')
    expect(destructiveStyle.outlineOffset).toBe('0px')
    expect(destructiveStyle.outlineColor).toBe(accent)
    expect(destructiveStyle.boxShadow).not.toBe(destructiveRestingShadow)
    expect(destructiveStyle.boxShadow).toContain(`${destructiveSeparator} 0px 0px 0px 1px inset`)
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
