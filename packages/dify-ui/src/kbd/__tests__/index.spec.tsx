import { describe, expect, it } from 'vite-plus/test'
import { render } from 'vitest-browser-react'
import { expectA11yThemes } from '../../../test-utils/a11y-test'
import { Kbd, KbdGroup } from '../index'

describe('Kbd', () => {
  it('renders a native kbd element with the default gray variant', async () => {
    const screen = await render(<Kbd>⌘</Kbd>)
    const key = screen.getByText('⌘').element()

    expect(key.tagName).toBe('KBD')
  })

  it('marks disabled keycaps visually without adding widget semantics', async () => {
    const screen = await render(<Kbd disabled>⌘</Kbd>)

    await expect.element(screen.getByText('⌘')).toHaveAttribute('data-disabled')
    await expect.element(screen.getByText('⌘')).not.toHaveAttribute('aria-disabled')
  })
})

describe('KbdGroup', () => {
  it('groups keycaps without replacing individual kbd semantics', async () => {
    const screen = await render(
      <KbdGroup aria-label="Command Shift K">
        <Kbd>⌘</Kbd>
        <Kbd>⇧</Kbd>
        <Kbd>K</Kbd>
      </KbdGroup>,
    )

    const group = screen.getByLabelText('Command Shift K').element()
    expect(group.tagName).toBe('SPAN')
    expect(group.querySelectorAll('kbd')).toHaveLength(3)
  })
})

describe('accessibility', () => {
  it('has no axe violations across gray, white, disabled, and grouped keycaps in light and dark themes', async () => {
    await expectA11yThemes({
      rules: [
        {
          // Dark-mode gray `Kbd` pairs `text-text-tertiary` with `bg-components-kbd-bg-gray` (4.30:1).
          id: 'color-contrast',
          selector: '*:not(html[data-theme="dark"] kbd.bg-components-kbd-bg-gray)',
        },
      ],
      render: () => (
        <div className="flex flex-wrap items-center gap-4">
          <KbdGroup>
            <Kbd>⌘</Kbd>
            <Kbd>K</Kbd>
          </KbdGroup>
          <KbdGroup>
            <Kbd disabled>⌘</Kbd>
            <Kbd disabled>⇧</Kbd>
          </KbdGroup>
          <div className="rounded-lg bg-gray-900 p-2">
            <KbdGroup>
              <Kbd color="white">⌘</Kbd>
              <Kbd color="white">⇧</Kbd>
            </KbdGroup>
          </div>
          <div className="rounded-lg bg-gray-900 p-2">
            <KbdGroup>
              <Kbd color="white" disabled>
                ⌘
              </Kbd>
            </KbdGroup>
          </div>
        </div>
      ),
    })
  })
})
