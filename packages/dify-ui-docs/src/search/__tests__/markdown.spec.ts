import { describe, expect, it } from 'vite-plus/test'
import { parseMarkdownPage } from '../markdown'

const page = `# Dialog

> A modal surface.

Intro with a [link](/x) and \`code\`.

\`\`\`tsx
## Not a heading
\`\`\`

## Usage guidelines

- Use \`Dialog\` for **modal** content.

## Examples

### Scrolling body

| Key | Action |
| --- | ------ |
| \`Esc\` | Closes |

## Examples
`

describe('parseMarkdownPage', () => {
  it('splits prose into heading sections with page-matching ids and plain text', () => {
    const { intro, sections } = parseMarkdownPage(page)
    expect(intro).toBe('A modal surface. Intro with a link and code.')
    expect(sections.map(({ id, parents, depth }) => ({ id, parents, depth }))).toEqual([
      { id: 'usage-guidelines', parents: [], depth: 2 },
      { id: 'examples', parents: [], depth: 2 },
      { id: 'scrolling-body', parents: ['Examples'], depth: 3 },
      { id: 'examples-1', parents: [], depth: 2 },
    ])
    expect(sections[0]?.text).toBe('Use Dialog for modal content.')
    expect(sections[2]?.text).toBe('Key Action Esc Closes')
  })
})
