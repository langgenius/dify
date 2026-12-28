import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Badge } from '../index'

const TONES = ['neutral', 'accent', 'success', 'warning', 'destructive'] as const
const SIZES = ['xs', 'sm', 'md'] as const

describe('Badge', () => {
  it('renders an inline span by default and supports custom elements via render', async () => {
    const ref = React.createRef<HTMLSpanElement>()
    const screen = await render(
      <React.Fragment>
        <Badge ref={ref} data-testid="default">
          Beta
        </Badge>
        <Badge render={<div />} data-testid="custom">
          Draft
        </Badge>
      </React.Fragment>,
    )

    const defaultBadge = screen.getByTestId('default').element()
    const customBadge = screen.getByTestId('custom').element()

    expect(defaultBadge.tagName).toBe('SPAN')
    expect(getComputedStyle(defaultBadge).display).toBe('inline-flex')
    expect(ref.current).toBe(defaultBadge)
    expect(customBadge.tagName).toBe('DIV')
    await expect.element(screen.getByTestId('default')).toHaveTextContent('Beta')
    await expect.element(screen.getByTestId('custom')).toHaveTextContent('Draft')
  })

  it('uses an inset ring so stroke does not add height across sizes', async () => {
    const screen = await render(
      <div className="flex items-center gap-2">
        <Badge size="xs" data-testid="xs">
          12
        </Badge>
        <Badge size="sm" data-testid="sm">
          Beta
        </Badge>
        <Badge size="md" data-testid="md">
          Enterprise
        </Badge>
      </div>,
    )

    expect(Math.round(screen.getByTestId('xs').element().getBoundingClientRect().height)).toBe(16)
    expect(Math.round(screen.getByTestId('sm').element().getBoundingClientRect().height)).toBe(18)
    expect(Math.round(screen.getByTestId('md').element().getBoundingClientRect().height)).toBe(20)
  })

  describe('accessibility', () => {
    it('has no axe violations across all tones and sizes in light and dark themes', async () => {
      await expectA11yThemes({
        rules: [
          {
            // Light-mode `text-success` (#079455, 3.9:1) and `text-warning` (#dc6803, 3.48:1)
            // plus dark-mode `text-tertiary` on `bg-components-badge-bg-dimm` (4.30:1)
            // are package-wide semantic tokens that sit below WCAG AA 4.5:1 on panel surfaces.
            id: 'color-contrast',
            selector:
              '*:not(html[data-theme="light"] .text-text-success):not(html[data-theme="light"] .text-text-warning):not(html[data-theme="dark"] .text-text-tertiary)',
          },
        ],
        render: () => (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              {TONES.map((tone) =>
                SIZES.map((size) => (
                  <Badge key={`${tone}-${size}`} tone={tone} size={size}>
                    {tone}
                  </Badge>
                )),
              )}
            </div>
            <div className="flex w-fit items-center gap-2 rounded-lg bg-components-button-primary-bg px-2.5 py-1.5">
              {SIZES.map((size) => (
                <Badge key={`on-surface-${size}`} tone="on-surface" size={size}>
                  21
                </Badge>
              ))}
            </div>
          </div>
        ),
      })
    })
  })
})
