import * as ReactDOM from 'react-dom'
import { describe, expect, it } from 'vite-plus/test'
import { Button } from '../../src/button'
import { expectA11yThemes } from '../a11y-test'

describe('expectA11yThemes', () => {
  it('passes accessible Dify UI markup in both light and dark themes', async () => {
    const visitedThemes: string[] = []

    await expectA11yThemes((theme) => {
      visitedThemes.push(theme)
      return <Button variant="primary">Save changes</Button>
    })

    expect(visitedThemes).toEqual(['light', 'dark'])
  })

  it('scans portaled content mounted on document.body', async () => {
    await expect(
      expectA11yThemes({
        themes: ['light'],
        render: () => ReactDOM.createPortal(<button type="button" />, document.body),
      }),
    ).rejects.toThrow(/button-name/)
  })

  it('collects violations across both light and dark themes in one run', async () => {
    await expect(
      expectA11yThemes({
        render: (theme) => (theme === 'dark' ? <button type="button" /> : <input type="text" />),
      }),
    ).rejects.toThrow(/\[light\] label[\s\S]*\[dark\] button-name/)
  })

  it('resets custom axe rules after each check so exclusions do not leak', async () => {
    await expectA11yThemes({
      themes: ['light'],
      rules: [{ id: 'button-name', selector: 'button:not([data-exempt])' }],
      render: () => <button type="button" data-exempt="" />,
    })

    await expect(
      expectA11yThemes({
        themes: ['light'],
        render: () => <button type="button" data-exempt="" />,
      }),
    ).rejects.toThrow(/button-name/)
  })

  it('restores theme, color-scheme, and body styles when play throws', async () => {
    const themeBefore = document.documentElement.getAttribute('data-theme')
    const colorSchemeBefore = document.documentElement.style.colorScheme
    const bodyBgBefore = document.body.style.backgroundColor
    const bodyColorBefore = document.body.style.color

    await expect(
      expectA11yThemes({
        themes: ['dark'],
        render: () => <Button>Action</Button>,
        play: () => {
          throw new Error('play failed')
        },
      }),
    ).rejects.toThrow('play failed')

    expect(document.documentElement.getAttribute('data-theme')).toBe(themeBefore)
    expect(document.documentElement.style.colorScheme).toBe(colorSchemeBefore)
    expect(document.body.style.backgroundColor).toBe(bodyBgBefore)
    expect(document.body.style.color).toBe(bodyColorBefore)
  })
})
