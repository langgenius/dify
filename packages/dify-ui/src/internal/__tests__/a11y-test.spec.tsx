import { describe, expect, it } from 'vite-plus/test'
import { Button } from '../../button'
import { expectA11yThemes } from '../a11y-test'

describe('expectA11yThemes', () => {
  it('passes accessible Dify UI markup in both light and dark themes', async () => {
    await expectA11yThemes(() => <Button variant="primary">Save changes</Button>)
  })

  it('detects accessibility violations and restores theme state afterwards', async () => {
    const themeBefore = document.documentElement.getAttribute('data-theme')

    await expect(
      expectA11yThemes({
        themes: ['light'],
        render: () => <button type="button" />,
      }),
    ).rejects.toThrow(/button-name/)

    expect(document.documentElement.getAttribute('data-theme')).toBe(themeBefore)
  })
})
