import { describe, expect, it } from 'vite-plus/test'
import { compareNavigation } from '../navigation-check'

const button = {
  section: 'components',
  sectionTitle: 'Components',
  slug: 'button',
  title: 'Button',
} as const

describe('compareNavigation', () => {
  it('accepts navigation and content that match one to one', () => {
    expect(compareNavigation([button], [{ key: 'components/button', title: 'Button' }])).toEqual([])
  })

  it('reports pages missing on either side and mismatched titles', () => {
    expect(
      compareNavigation(
        [button, { ...button, slug: 'dialog', title: 'Dialog' }],
        [
          { key: 'components/button', title: 'Buttons' },
          { key: 'components/select', title: 'Select' },
        ],
      ),
    ).toEqual([
      'content/components/button/page.mdx has the title "Buttons", navigation says "Button"',
      'Navigation lists components/dialog, but content/components/dialog/page.mdx does not exist',
      'content/components/select/page.mdx is not listed in src/site/navigation.ts',
    ])
  })
})
