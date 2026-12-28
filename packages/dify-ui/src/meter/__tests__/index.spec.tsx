import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Meter, MeterIndicator, MeterLabel, MeterTrack, MeterValue } from '../index'

describe('Meter compound primitives', () => {
  it('exposes role="meter" with ARIA value metadata', async () => {
    const screen = await render(
      <Meter value={40} aria-label="Quota">
        <MeterTrack>
          <MeterIndicator />
        </MeterTrack>
      </Meter>,
    )

    const meter = screen.getByLabelText('Quota')
    await expect.element(meter).toHaveAttribute('role', 'meter')
    await expect.element(meter).toHaveAttribute('aria-valuemin', '0')
    await expect.element(meter).toHaveAttribute('aria-valuemax', '100')
    await expect.element(meter).toHaveAttribute('aria-valuenow', '40')
  })

  it('respects custom min and max', async () => {
    const screen = await render(
      <Meter value={3} min={1} max={5} aria-label="Quota">
        <MeterTrack>
          <MeterIndicator />
        </MeterTrack>
      </Meter>,
    )

    const meter = screen.getByLabelText('Quota')
    await expect.element(meter).toHaveAttribute('aria-valuemin', '1')
    await expect.element(meter).toHaveAttribute('aria-valuemax', '5')
    await expect.element(meter).toHaveAttribute('aria-valuenow', '3')
  })

  it('sets indicator width from value/min/max', async () => {
    const screen = await render(
      <Meter value={42} aria-label="Quota">
        <MeterTrack>
          <MeterIndicator data-testid="indicator" />
        </MeterTrack>
      </Meter>,
    )

    const indicator = screen.getByTestId('indicator').element() as HTMLElement
    expect(indicator.getAttribute('style')).toContain('width: 42%')
  })

  it('forwards className to MeterTrack', async () => {
    const screen = await render(
      <Meter value={10} aria-label="Quota">
        <MeterTrack className="custom-track" data-testid="track">
          <MeterIndicator />
        </MeterTrack>
      </Meter>,
    )

    const track = screen.getByTestId('track').element() as HTMLElement
    expect(track.className).toContain('custom-track')
  })

  it('renders MeterLabel and MeterValue inside a compound layout', async () => {
    const screen = await render(
      <Meter
        value={0.42}
        min={0}
        max={1}
        format={{ style: 'percent', maximumFractionDigits: 0 }}
        aria-label="Score"
      >
        <MeterLabel>Score</MeterLabel>
        <MeterTrack>
          <MeterIndicator />
        </MeterTrack>
        <MeterValue />
      </Meter>,
    )

    await expect.element(screen.getByText('Score')).toBeInTheDocument()
    await expect.element(screen.getByText('42%')).toBeInTheDocument()
  })

  describe('accessibility', () => {
    it('has no axe violations across tones and composed label/value layouts in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex w-[320px] flex-col gap-4">
          <Meter value={42} aria-label="Quota used">
            <MeterTrack>
              <MeterIndicator />
            </MeterTrack>
          </Meter>
          <Meter value={85} aria-label="Storage warning">
            <div className="flex items-center justify-between">
              <MeterLabel>Storage</MeterLabel>
              <MeterValue />
            </div>
            <MeterTrack className="mt-2">
              <MeterIndicator tone="warning" />
            </MeterTrack>
          </Meter>
          <Meter value={100} aria-label="Quota exhausted">
            <MeterTrack>
              <MeterIndicator tone="error" />
            </MeterTrack>
          </Meter>
        </div>
      ))
    })
  })
})
