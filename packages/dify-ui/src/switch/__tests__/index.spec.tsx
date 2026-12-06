import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { DirectionProvider } from '../../direction-provider'
import { Field, FieldDescription, FieldLabel } from '../../field'
import { expectA11yThemes } from '../../internal/a11y-test'
import { Switch, SwitchSkeleton } from '../index'

const getThumb = (switchElement: HTMLElement | SVGElement) => switchElement.querySelector('span')

describe('Switch', () => {
  it('should expose disabled state and stay out of the tab order', async () => {
    const screen = await render(<Switch checked={false} disabled />)

    const switchElement = screen.getByRole('switch')

    await expect.element(switchElement).toBeDisabled()
    await expect.element(switchElement).toHaveAttribute('tabindex', '-1')
    await expect.element(switchElement).toHaveAttribute('data-disabled', '')
  })

  it('should reflect checked state on the root and thumb', async () => {
    const screen = await render(<Switch checked={false} />)
    const switchElement = screen.getByRole('switch').element()
    const thumb = getThumb(switchElement)

    expect(thumb).not.toHaveAttribute('data-checked')

    await screen.rerender(<Switch checked={true} />)

    await expect.element(screen.getByRole('switch')).toHaveAttribute('data-checked', '')
    expect(getThumb(screen.getByRole('switch').element())).toHaveAttribute('data-checked', '')
  })

  it.each([false, true])(
    'should keep a read-only switch unchanged on hover and click (checked: %s)',
    async (checked) => {
      const screen = await render(<Switch readOnly defaultChecked={checked} aria-label="Sync" />)
      const switchElement = screen.getByRole('switch', { name: 'Sync' })
      const rootStyle = getComputedStyle(switchElement.element())
      const thumbStyle = getComputedStyle(getThumb(switchElement.element())!)
      const resting = [rootStyle.backgroundColor, thumbStyle.backgroundColor, thumbStyle.boxShadow]

      await userEvent.hover(switchElement)
      expect([rootStyle.backgroundColor, thumbStyle.backgroundColor, thumbStyle.boxShadow]).toEqual(
        resting,
      )
      expect(rootStyle.cursor).toBe('default')
      await switchElement.click()
      await expect.element(switchElement).toHaveAttribute('aria-checked', String(checked))
    },
  )

  describe('loading state', () => {
    it('should render as disabled when loading', async () => {
      const screen = await render(<Switch checked={false} loading />)

      const switchElement = screen.getByRole('switch')
      await expect.element(switchElement).toHaveAttribute('aria-busy', 'true')
      await expect.element(switchElement).toHaveAttribute('data-disabled', '')
    })

    it('should show spinner icon for md and lg sizes', async () => {
      const screen = await render(<Switch checked={false} loading size="md" />)
      expect(screen.container.querySelector('span[aria-hidden="true"] i')).toBeInTheDocument()

      await screen.rerender(<Switch checked={false} loading size="lg" />)
      expect(screen.container.querySelector('span[aria-hidden="true"] i')).toBeInTheDocument()
    })

    it('should not show spinner for xs and sm sizes', async () => {
      const screen = await render(<Switch checked={false} loading size="xs" />)
      expect(screen.container.querySelector('span[aria-hidden="true"] i')).not.toBeInTheDocument()

      await screen.rerender(<Switch checked={false} loading size="sm" />)
      expect(screen.container.querySelector('span[aria-hidden="true"] i')).not.toBeInTheDocument()
    })
  })
})

describe('Switch change cancellation', () => {
  it('lets event details cancel an uncontrolled change', async () => {
    const screen = await render(
      <Switch
        aria-label="Notifications"
        defaultChecked={false}
        onCheckedChange={(checked, details) => {
          if (checked) details.cancel()
        }}
      />,
    )

    await screen.getByRole('switch').click()
    await expect.element(screen.getByRole('switch')).not.toBeChecked()
  })
})

describe('Switch interactive flows', () => {
  it('toggles controlled state and updates associated field description on click', async () => {
    function ControlledSwitchExample() {
      const [enabled, setEnabled] = React.useState(false)
      return (
        <Field name="autoRetry" className="w-72">
          <FieldLabel className="flex items-center justify-between gap-3">
            <span>Enable auto retry</span>
            <Switch checked={enabled} onCheckedChange={setEnabled} />
          </FieldLabel>
          <FieldDescription>
            {enabled ? 'Failures will retry automatically.' : 'Failures require manual retry.'}
          </FieldDescription>
        </Field>
      )
    }

    const screen = await render(<ControlledSwitchExample />)
    const switchControl = screen.getByRole('switch', { name: 'Enable auto retry' })
    await expect.element(switchControl).toHaveAttribute('aria-checked', 'false')
    await expect.element(screen.getByText('Failures require manual retry.')).toBeVisible()

    await switchControl.click()

    await expect.element(switchControl).toHaveAttribute('aria-checked', 'true')
    await expect.element(screen.getByText('Failures will retry automatically.')).toBeVisible()
  })

  it('moves checked thumbs left in RTL and keeps loading indicators opposite the thumb', async () => {
    const screen = await render(
      <DirectionProvider direction="rtl">
        <div lang="ar" dir="rtl" className="grid w-80 gap-6">
          <div className="grid gap-3">
            {(['xs', 'sm', 'md', 'lg'] as const).map((size) => (
              <Field key={size} name={`rtl-${size}`}>
                <FieldLabel className="flex items-center justify-between gap-3">
                  <span>{`تبديل (${size})`}</span>
                  <Switch size={size} defaultChecked={false} />
                </FieldLabel>
              </Field>
            ))}
          </div>
          <div className="grid gap-3">
            {(['md', 'lg'] as const).flatMap((size) =>
              [false, true].map((checked) => (
                <Field key={`${size}-${checked}`} name={`rtl-loading-${size}-${checked}`}>
                  <FieldLabel className="flex items-center justify-between gap-3">
                    <span>{`جارٍ التحميل — ${checked ? 'مفعّل' : 'متوقف'} (${size})`}</span>
                    <Switch size={size} checked={checked} loading />
                  </FieldLabel>
                </Field>
              )),
            )}
          </div>
        </div>
      </DirectionProvider>,
    )

    for (const size of ['xs', 'sm', 'md', 'lg']) {
      const control = screen.getByRole('switch', { name: `تبديل (${size})` })
      const controlElement = control.element()
      const thumb = controlElement.querySelector('span')!
      const trackBounds = controlElement.getBoundingClientRect()
      const uncheckedBounds = thumb.getBoundingClientRect()

      await expect.element(control).not.toBeChecked()
      expect(uncheckedBounds.right).toBeLessThanOrEqual(trackBounds.right)

      await control.click()
      await expect.element(control).toBeChecked()
      await Promise.all(
        controlElement.getAnimations({ subtree: true }).map((animation) => animation.finished),
      )
      const checkedBounds = thumb.getBoundingClientRect()
      expect(checkedBounds.left).toBeLessThan(uncheckedBounds.left)
      expect(checkedBounds.left).toBeGreaterThanOrEqual(trackBounds.left)
      expect(checkedBounds.right).toBeLessThanOrEqual(trackBounds.right)

      await userEvent.keyboard(' ')
      await expect.element(control).not.toBeChecked()
      await Promise.all(
        controlElement.getAnimations({ subtree: true }).map((animation) => animation.finished),
      )
      expect(thumb.getBoundingClientRect().left).toBeCloseTo(uncheckedBounds.left)
    }

    for (const size of ['md', 'lg']) {
      for (const state of ['off', 'on']) {
        const control = screen.getByRole('switch', {
          name: `جارٍ التحميل — ${state === 'on' ? 'مفعّل' : 'متوقف'} (${size})`,
        })
        const controlElement = control.element()
        await expect.element(control).toHaveAttribute('aria-disabled', 'true')
        await expect.element(control).toHaveAttribute('aria-checked', String(state === 'on'))
        const [thumb, spinner] = controlElement.querySelectorAll('span')
        const trackBounds = controlElement.getBoundingClientRect()
        const thumbBounds = thumb!.getBoundingClientRect()
        const spinnerBounds = spinner!.getBoundingClientRect()
        for (const bounds of [thumbBounds, spinnerBounds]) {
          expect(bounds.left).toBeGreaterThanOrEqual(trackBounds.left)
          expect(bounds.right).toBeLessThanOrEqual(trackBounds.right)
        }
        expect(
          state === 'on'
            ? thumbBounds.right <= spinnerBounds.left
            : spinnerBounds.right <= thumbBounds.left,
        ).toBe(true)
      }
    }
  })
})

describe('accessibility', () => {
  it('has no axe violations across sizes, states, loading, and skeleton in light and dark themes', async () => {
    await expectA11yThemes(() => (
      <div className="grid w-72 gap-3">
        <Field name="autoRetry">
          <FieldLabel className="flex items-center justify-between gap-3">
            <span>Enable auto retry</span>
            <Switch defaultChecked />
          </FieldLabel>
          <FieldDescription>Failures will retry automatically.</FieldDescription>
        </Field>
        <Switch aria-label="Disabled switch" checked={false} disabled />
        <Switch aria-label="Loading switch" size="lg" checked loading />
        <SwitchSkeleton size="md" aria-hidden="true" />
      </div>
    ))
  })
})
