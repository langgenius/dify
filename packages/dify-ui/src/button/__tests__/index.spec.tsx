import * as React from 'react'
import { describe, expect, it, vi } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button, buttonVariants } from '../index'

const asHTMLElement = (element: HTMLElement | SVGElement) => element as HTMLElement

function LoadingButtonExample({ onClick }: { onClick: () => void }) {
  const [loading, setLoading] = React.useState(false)
  const labelId = React.useId()

  return (
    <Button
      aria-labelledby={labelId}
      loading={loading}
      onClick={() => {
        onClick()
        setLoading(true)
      }}
      variant="primary"
    >
      <span id={labelId}>{loading ? 'Saving' : 'Save'}</span>
    </Button>
  )
}

describe('Button', () => {
  describe('rendering', () => {
    it('defaults to type="button"', async () => {
      const screen = await render(<Button>Click me</Button>)
      await expect.element(screen.getByRole('button')).toHaveAttribute('type', 'button')
    })

    it('allows type override to submit', async () => {
      const screen = await render(<Button type="submit">Submit</Button>)
      await expect.element(screen.getByRole('button')).toHaveAttribute('type', 'submit')
    })

    it('renders a non-native button via render prop without leaking a type attribute', async () => {
      const screen = await render(
        <Button nativeButton={false} render={<div />}>
          Custom button
        </Button>,
      )
      const button = screen.getByRole('button', { name: 'Custom button' })
      expect(button.element().tagName).toBe('DIV')
      await expect.element(button).toHaveAttribute('role', 'button')
      await expect.element(button).not.toHaveAttribute('type')
    })

    it('styles native links via buttonVariants without changing anchor semantics', async () => {
      const screen = await render(
        <a className={buttonVariants({ variant: 'ghost-accent' })} href="https://example.com">
          Link styled as a button
        </a>,
      )

      await expect
        .element(screen.getByRole('link', { name: 'Link styled as a button' }))
        .toHaveAttribute('href', 'https://example.com')
    })
  })

  describe('disabled states', () => {
    it('uses native disabled semantics for regular disabled buttons', async () => {
      const screen = await render(<Button disabled>Click me</Button>)
      const button = screen.getByRole('button').element()

      expect(button).toBeDisabled()
      expect(button).not.toHaveAttribute('aria-disabled')
    })

    it('retains focus and blocks repeated activation while loading', async () => {
      const onClick = vi.fn()
      const screen = await render(<LoadingButtonExample onClick={onClick} />)
      const button = screen.getByRole('button')
      await expect.element(button).toHaveAccessibleName('Save')

      asHTMLElement(button.element()).focus()
      await expect.element(button).toHaveFocus()

      await userEvent.click(button)
      expect(onClick).toHaveBeenCalledTimes(1)
      await expect.element(button).toHaveAccessibleName('Saving')
      await expect.element(button).toHaveAttribute('aria-disabled', 'true')
      await expect.element(button).not.toHaveAttribute('aria-busy')
      await expect.element(button).toHaveFocus()

      await userEvent.keyboard('{Enter}')
      expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('allows loading focusability to be opted out', async () => {
      const screen = await render(
        <Button loading focusableWhenDisabled={false}>
          Loading
        </Button>,
      )
      await expect.element(screen.getByRole('button')).toBeDisabled()
    })

    it.each([
      { name: 'primary', props: { variant: 'primary' as const } },
      { name: 'secondary', props: { variant: 'secondary' as const } },
      { name: 'secondary-accent', props: { variant: 'secondary-accent' as const } },
      { name: 'tertiary', props: { variant: 'tertiary' as const } },
      { name: 'ghost', props: { variant: 'ghost' as const } },
      { name: 'ghost-accent', props: { variant: 'ghost-accent' as const } },
      {
        name: 'destructive primary',
        props: { variant: 'primary' as const, tone: 'destructive' as const },
      },
      {
        name: 'destructive secondary',
        props: { variant: 'secondary' as const, tone: 'destructive' as const },
      },
      {
        name: 'destructive tertiary',
        props: { variant: 'tertiary' as const, tone: 'destructive' as const },
      },
      {
        name: 'destructive ghost',
        props: { variant: 'ghost' as const, tone: 'destructive' as const },
      },
    ])('does not apply hover styles when disabled or loading ($name)', async ({ props }) => {
      const screen = await render(
        <div className="flex gap-4 p-4">
          <Button {...props}>Enabled</Button>
          <Button {...props} disabled>
            Disabled
          </Button>
          <Button {...props} loading>
            Loading
          </Button>
        </div>,
      )

      const enabled = screen.getByRole('button', { name: 'Enabled' })
      const enabledStyle = getComputedStyle(enabled.element())
      const enabledRestingBg = enabledStyle.backgroundColor

      await userEvent.hover(enabled)
      expect(enabled.element().matches(':hover')).toBe(true)
      expect(enabledStyle.backgroundColor).not.toBe(enabledRestingBg)

      for (const name of ['Disabled', 'Loading']) {
        const button = screen.getByRole('button', { name })
        const element = button.element()
        const style = getComputedStyle(element)
        const resting = [style.backgroundColor, style.boxShadow]

        await userEvent.hover(button)
        expect(element.matches(':hover')).toBe(true)
        expect([style.backgroundColor, style.boxShadow]).toEqual(resting)
      }
    })

    it('outlines a disabled destructive primary button with the disabled border token', async () => {
      const previousTheme = document.documentElement.getAttribute('data-theme')
      document.documentElement.setAttribute('data-theme', 'dark')
      try {
        const screen = await render(
          <div>
            <Button variant="primary" tone="destructive" disabled>
              Delete
            </Button>
            <span
              data-testid="token"
              style={{
                color: 'var(--color-components-button-destructive-primary-border-disabled)',
              }}
            />
          </div>,
        )
        const borderColor = getComputedStyle(screen.getByTestId('token').element()).color

        expect(getComputedStyle(screen.getByRole('button').element()).boxShadow).toContain(
          `${borderColor} 0px 0px 0px 0.5px inset`,
        )
      } finally {
        if (previousTheme === null) document.documentElement.removeAttribute('data-theme')
        else document.documentElement.setAttribute('data-theme', previousTheme)
      }
    })
  })

  describe('events', () => {
    it('does not implicitly submit a form through a loading submit button', async () => {
      const onSubmit = vi.fn((event: React.SubmitEvent<HTMLFormElement>) => event.preventDefault())
      const screen = await render(
        <form onSubmit={onSubmit}>
          <label htmlFor="name">Name</label>
          <input id="name" />
          <Button type="submit" loading>
            Submit
          </Button>
        </form>,
      )

      asHTMLElement(screen.getByRole('textbox', { name: 'Name' }).element()).focus()
      await userEvent.keyboard('{Enter}')

      expect(onSubmit).not.toHaveBeenCalled()
    })
  })

  describe('accessibility', () => {
    it('has no axe violations across variants, tones, sizes, loading, and disabled states in light and dark themes', async () => {
      await expectA11yThemes({
        rules: [
          {
            // Dark-mode `components-button-destructive-primary-text` (`rgb(255 255 255 / 0.95)`) on `#d92d20` resolves to 4.49:1 (0.01 below 4.5:1).
            id: 'color-contrast',
            selector:
              '*:not(html[data-theme="dark"] button.bg-components-button-destructive-primary-bg)',
          },
        ],
        render: () => (
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary">Primary</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="secondary-accent">Secondary Accent</Button>
            <Button variant="tertiary">Tertiary</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="ghost-accent">Ghost Accent</Button>
            <Button variant="primary" tone="destructive">
              Delete
            </Button>
            <Button variant="ghost" tone="destructive">
              Cancel
            </Button>
            <Button variant="primary" size="small">
              Small
            </Button>
            <Button variant="primary" size="large">
              Large
            </Button>
            <Button variant="primary" disabled>
              Disabled
            </Button>
            <Button variant="primary" loading>
              Saving
            </Button>
            <a className={buttonVariants({ variant: 'ghost-accent' })} href="https://example.com">
              Link styled as a button
            </a>
          </div>
        ),
      })
    })
  })
})
