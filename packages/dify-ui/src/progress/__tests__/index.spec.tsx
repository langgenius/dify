import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import {
  Progress,
  ProgressCircle,
  ProgressIndicator,
  ProgressLabel,
  ProgressTrack,
  ProgressValue,
} from '../index'

describe('ProgressCircle', () => {
  it('exposes progressbar semantics through Base UI Progress', async () => {
    const screen = await render(<ProgressCircle value={40} aria-label="Uploading" />)

    const progress = screen.getByLabelText('Uploading')

    await expect.element(progress).toHaveAttribute('role', 'progressbar')
    await expect.element(progress).toHaveAttribute('aria-valuemin', '0')
    await expect.element(progress).toHaveAttribute('aria-valuemax', '100')
    await expect.element(progress).toHaveAttribute('aria-valuenow', '40')
  })

  it('supports custom min and max', async () => {
    const screen = await render(
      <ProgressCircle value={3} min={1} max={5} aria-label="Installing" />,
    )

    const progress = screen.getByLabelText('Installing')

    await expect.element(progress).toHaveAttribute('aria-valuemin', '1')
    await expect.element(progress).toHaveAttribute('aria-valuemax', '5')
    await expect.element(progress).toHaveAttribute('aria-valuenow', '3')
  })

  it('renders indeterminate state when value is null', async () => {
    const screen = await render(<ProgressCircle value={null} aria-label="Processing" />)
    const progress = screen.getByLabelText('Processing')

    await expect.element(progress).toHaveAttribute('role', 'progressbar')
    await expect.element(progress).toHaveAttribute('data-indeterminate')
    await expect.element(progress).not.toHaveAttribute('aria-valuenow')
  })
})

describe('Progress bar', () => {
  it('draws the indicator only while the value is known', async () => {
    const screen = await render(
      <Progress value={42} aria-label="Exporting">
        <ProgressTrack>
          <ProgressIndicator data-testid="indicator" />
        </ProgressTrack>
      </Progress>,
    )

    await expect.element(screen.getByTestId('indicator')).toBeVisible()

    await screen.rerender(
      <Progress value={null} aria-label="Exporting">
        <ProgressTrack>
          <ProgressIndicator data-testid="indicator" />
        </ProgressTrack>
      </Progress>,
    )

    await expect.element(screen.getByTestId('indicator')).not.toBeVisible()
  })

  describe('accessibility', () => {
    it('has no axe violations across circle and linear determinate/indeterminate progress in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex w-[320px] flex-col gap-4">
          <div className="flex items-center gap-3">
            <ProgressCircle value={62} color="gray" size="small" aria-label="Gray progress" />
            <ProgressCircle value={62} color="blue" size="medium" aria-label="Blue progress" />
            <ProgressCircle value={62} color="warning" size="large" aria-label="Warning progress" />
            <ProgressCircle value={62} color="error" size="medium" aria-label="Error progress" />
            <ProgressCircle value={null} color="gray" size="medium" aria-label="Processing" />
          </div>

          <Progress value={42}>
            <div className="flex items-center justify-between">
              <ProgressLabel>Exporting logs</ProgressLabel>
              <ProgressValue />
            </div>
            <ProgressTrack className="mt-2">
              <ProgressIndicator />
            </ProgressTrack>
          </Progress>

          <Progress value={null}>
            <ProgressLabel>Preparing export</ProgressLabel>
            <ProgressTrack className="mt-2">
              <ProgressIndicator />
            </ProgressTrack>
          </Progress>
        </div>
      ))
    })
  })
})
