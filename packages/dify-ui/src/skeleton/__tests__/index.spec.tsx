import * as React from 'react'
import { describe, expect, it, onTestFinished } from 'vite-plus/test'
import { cdp } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Skeleton, SkeletonText } from '../index'

async function emulateMedia(name: string, value: string) {
  onTestFinished(async () => {
    await cdp().send('Emulation.setEmulatedMedia', { features: [{ name, value: '' }] })
  })
  await cdp().send('Emulation.setEmulatedMedia', { features: [{ name, value }] })
}

const backgroundOf = (element: Element) => getComputedStyle(element).backgroundColor

describe('Skeleton', () => {
  it('hides placeholders from assistive technology whatever the caller passes', async () => {
    const screen = await render(
      <React.Fragment>
        {/* @ts-expect-error Skeleton is always decorative */}
        <Skeleton aria-hidden={false} data-testid="shape" />
        {/* @ts-expect-error SkeletonText is always decorative */}
        <SkeletonText aria-hidden={false} data-testid="text" />
      </React.Fragment>,
    )

    await expect.element(screen.getByTestId('shape')).toHaveAttribute('aria-hidden', 'true')
    await expect.element(screen.getByTestId('text')).toHaveAttribute('aria-hidden', 'true')
  })

  it.each([
    { name: 'system-2xs-regular', className: 'system-2xs-regular' },
    { name: 'system-sm-medium', className: 'system-sm-medium' },
    { name: 'body-md-regular', className: 'body-md-regular' },
    { name: 'title-3xl-semi-bold', className: 'title-3xl-semi-bold' },
    { name: 'an overridden line height', className: 'text-sm leading-7' },
  ])('keeps the height of the text it stands in for with $name', async ({ className }) => {
    const screen = await render(
      <React.Fragment>
        <p data-testid="lines" className={className}>
          Knowledge base
          <br />
          Updated today
        </p>
        <div data-testid="placeholder">
          <SkeletonText className={className} />
          <SkeletonText className={className} />
        </div>
      </React.Fragment>,
    )

    const lines = screen.getByTestId('lines').element().getBoundingClientRect()
    const placeholder = screen.getByTestId('placeholder').element().getBoundingClientRect()

    expect(lines.height).toBeGreaterThan(0)
    expect(placeholder.height).toBeCloseTo(lines.height, 1)
  })

  it('keeps its color and motion whatever the caller or a parent adds', async () => {
    const screen = await render(
      <React.Fragment>
        <Skeleton className="size-10" data-testid="plain" />
        <div className="*:animate-none *:bg-red-500">
          <Skeleton className="size-10 animate-none bg-red-500" data-testid="restyled" />
        </div>
      </React.Fragment>,
    )

    const plain = screen.getByTestId('plain').element()
    const restyled = screen.getByTestId('restyled').element()
    expect(backgroundOf(plain)).not.toBe('rgba(0, 0, 0, 0)')
    expect(backgroundOf(restyled)).toBe(backgroundOf(plain))
    expect(restyled.getAnimations()).toHaveLength(1)
  })

  it('stays visible in forced colors', async () => {
    await emulateMedia('forced-colors', 'active')
    const screen = await render(
      <React.Fragment>
        <Skeleton className="size-10" data-testid="shape" />
        <span data-testid="gray" style={{ background: 'GrayText', forcedColorAdjust: 'none' }} />
      </React.Fragment>,
    )

    expect(backgroundOf(screen.getByTestId('shape').element())).toBe(
      backgroundOf(screen.getByTestId('gray').element()),
    )
  })

  it('stays still for a short load and pulses only once the wait gets long', async () => {
    const screen = await render(<Skeleton className="size-10" data-testid="shape" />)

    const shape = screen.getByTestId('shape').element()
    const [pulse] = shape.getAnimations()
    expect(pulse).toBeDefined()
    pulse!.pause()

    pulse!.currentTime = 900
    expect(getComputedStyle(shape).opacity).toBe('1')
    pulse!.currentTime = 2000
    expect(Number(getComputedStyle(shape).opacity)).toBeCloseTo(0.5)
  })

  it('never moves when reduced motion is preferred', async () => {
    await emulateMedia('prefers-reduced-motion', 'reduce')
    const screen = await render(<Skeleton className="size-10" data-testid="shape" />)

    expect(screen.getByTestId('shape').element().getAnimations()).toHaveLength(0)
  })

  describe('accessibility', () => {
    it('has no axe violations inside a named loading region in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div role="status" aria-label="Loading">
          <Skeleton className="size-10 rounded-[10px]" />
          <SkeletonText className="w-36 system-sm-medium" />
        </div>
      ))
    })
  })
})
