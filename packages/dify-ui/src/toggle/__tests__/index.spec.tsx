import { describe, expect, it } from 'vite-plus/test'
import { userEvent } from 'vite-plus/test/browser'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Button } from '../../button'
import { IconButton } from '../../icon-button'
import { Toggle } from '../index'

describe('Toggle', () => {
  it('composes pressed semantics into one IconButton DOM element', async () => {
    const screen = await render(
      <Toggle
        defaultPressed
        render={
          <IconButton aria-label="Favorite">
            <span aria-hidden="true" className="i-ri-star-fill size-4" />
          </IconButton>
        }
      />,
    )

    const toggle = screen.getByRole('button', { name: 'Favorite' })
    await expect.element(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelectorAll('button')).toHaveLength(1)

    await userEvent.click(toggle)
    await expect.element(toggle).toHaveAttribute('aria-pressed', 'false')
  })

  describe('accessibility', () => {
    it('has no axe violations across icon and text toggles in pressed and unpressed states in light and dark themes', async () => {
      await expectA11yThemes(() => (
        <div className="flex items-center gap-3">
          <Toggle
            render={
              <IconButton aria-label="Favorite">
                <span aria-hidden="true" className="i-ri-star-line size-4" />
              </IconButton>
            }
          />
          <Toggle
            defaultPressed
            className="data-pressed:bg-state-accent-active data-pressed:text-text-accent"
            render={
              <IconButton aria-label="Dislike">
                <span aria-hidden="true" className="i-ri-thumb-down-line size-4" />
              </IconButton>
            }
          />
          <Toggle
            defaultPressed
            className="data-pressed:bg-state-accent-active data-pressed:text-text-accent"
            render={<Button size="small" variant="tertiary" />}
          >
            Pin to sidebar
          </Toggle>
        </div>
      ))
    })
  })
})
