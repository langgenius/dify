import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { StatusDot, StatusDotSkeleton } from '../index'

describe('StatusDot', () => {
  it('hides the visual indicator and its loading placeholder from assistive technology', async () => {
    const screen = await render(
      <React.Fragment>
        <StatusDot data-testid="dot" />
        <StatusDotSkeleton data-testid="skeleton" />
      </React.Fragment>,
    )

    await expect.element(screen.getByTestId('dot')).toHaveAttribute('aria-hidden', 'true')
    await expect.element(screen.getByTestId('skeleton')).toHaveAttribute('aria-hidden', 'true')
  })

  it('does not allow consumers to override the decorative contract', async () => {
    const screen = await render(
      <React.Fragment>
        {/* @ts-expect-error StatusDot is always decorative */}
        <StatusDot aria-hidden={false} data-testid="dot" />
        {/* @ts-expect-error Status semantics belong to the surrounding component */}
        <StatusDot aria-label="Active" data-testid="labelled-dot" />
        {/* @ts-expect-error StatusDotSkeleton is always decorative */}
        <StatusDotSkeleton aria-hidden={false} data-testid="skeleton" />
      </React.Fragment>,
    )

    await expect.element(screen.getByTestId('dot')).toHaveAttribute('aria-hidden', 'true')
    await expect.element(screen.getByTestId('labelled-dot')).toHaveAttribute('aria-hidden', 'true')
    await expect.element(screen.getByTestId('skeleton')).toHaveAttribute('aria-hidden', 'true')
  })

  describe('accessibility', () => {
    it('has no axe violations across all statuses, sizes, and skeleton in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex flex-wrap items-center gap-4">
          {(['success', 'warning', 'error', 'normal', 'disabled'] as const).map((status) => (
            <div key={status} className="flex items-center gap-1.5">
              <StatusDot status={status} size="small" />
              <StatusDot status={status} size="medium" />
              <span className="system-xs-medium text-text-secondary">{status}</span>
            </div>
          ))}
          <StatusDotSkeleton size="small" />
          <StatusDotSkeleton size="medium" />
        </div>
      ))
    })
  })
})
