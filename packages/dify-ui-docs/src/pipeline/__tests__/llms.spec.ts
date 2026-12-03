import { describe, expect, it } from 'vite-plus/test'
import { findJsxResidue, llmsFull, llmsIndex, pageMarkdown } from '../llms'

const page = {
  title: 'Button',
  description: 'A button that triggers an action.',
  markdownUrl: '/components/button.md',
  body: '## Usage\n\nUse it.\n\n```tsx\n<Button>Save</Button>\n```',
}

describe('findJsxResidue', () => {
  it('ignores JSX inside fenced and inline code', () => {
    expect(
      findJsxResidue(
        'Render `<Button>` like this:\n\n```tsx\nimport { Button } from "x"\n<Button />\n```',
      ),
    ).toEqual([])
  })

  it('reports components, imports and expressions left in prose', () => {
    expect(
      findJsxResidue('<Demo src="./demos/hero.tsx" />\n\nimport { X } from "y"\n\nValue: {count}'),
    ).toEqual(['<Demo', 'import { X } from "y"', '{ X }', '{count}'])
  })
})

describe('pageMarkdown', () => {
  it('adds the title and description', () => {
    expect(pageMarkdown(page)).toBe(
      '# Button\n\n> A button that triggers an action.\n\n## Usage\n\nUse it.\n\n```tsx\n<Button>Save</Button>\n```\n',
    )
  })

  it('fails when the body is an unrendered Markdown component', () => {
    expect(() => pageMarkdown({ ...page, body: '<_markdown />' })).toThrow(/<_markdown/)
  })

  it('fails when the body still contains MDX', () => {
    expect(() => pageMarkdown({ ...page, body: '<ApiReference module="button" />' })).toThrow(
      /\/components\/button\.md contains MDX that has no Markdown form: <ApiReference/,
    )
  })
})

describe('llms files', () => {
  const sections = [
    { title: 'Get started', pages: [] },
    { title: 'Components', pages: [page] },
  ]

  it('lists pages by section and skips empty sections', () => {
    expect(llmsIndex(sections)).toContain(
      '## Components\n\n- [Button](/components/button.md): A button that triggers an action.\n',
    )
    expect(llmsIndex(sections)).not.toContain('## Get started')
  })

  it('nests every page under its section and leaves code untouched', () => {
    const full = llmsFull(sections)
    expect(full).toContain(
      '## Components\n\n### Button\n\n> A button that triggers an action.\n\n#### Usage',
    )
    expect(full).toContain('```tsx\n<Button>Save</Button>\n```')
  })
})
