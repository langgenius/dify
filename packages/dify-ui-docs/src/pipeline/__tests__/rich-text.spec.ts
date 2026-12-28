import { describe, expect, it } from 'vite-plus/test'
import { parseRichText, richTextToMarkdown } from '../rich-text'

describe('parseRichText', () => {
  it('parses code, strong text, links and JSDoc links into inline nodes', () => {
    expect(
      parseRichText('Uses `cn` with **strong [docs](https://base-ui.com)** and {@link Button}.'),
    ).toEqual([
      [
        { type: 'text', value: 'Uses ' },
        { type: 'code', value: 'cn' },
        { type: 'text', value: ' with ' },
        {
          type: 'strong',
          children: [
            { type: 'text', value: 'strong ' },
            {
              type: 'link',
              href: 'https://base-ui.com',
              children: [{ type: 'text', value: 'docs' }],
            },
          ],
        },
        { type: 'text', value: ' and ' },
        { type: 'code', value: 'Button' },
        { type: 'text', value: '.' },
      ],
    ])
  })

  it('joins wrapped lines and splits paragraphs on blank lines', () => {
    expect(parseRichText('First line\ncontinues.\n\nSecond paragraph.')).toEqual([
      [{ type: 'text', value: 'First line continues.' }],
      [{ type: 'text', value: 'Second paragraph.' }],
    ])
  })

  it('wraps bare component tags from upstream JSDoc as inline code', () => {
    expect(richTextToMarkdown(parseRichText('Within the nearest <Drawer.Provider>.'))).toBe(
      'Within the nearest `<Drawer.Provider>`.',
    )
  })
})

describe('richTextToMarkdown', () => {
  it('serializes back to the Markdown it was parsed from', () => {
    const markdown = 'Set `size` on **every [Button](https://example.com/button)**.\n\nThen ship.'
    expect(richTextToMarkdown(parseRichText(markdown))).toBe(markdown)
  })

  it('joins paragraphs with a custom separator for table cells', () => {
    expect(richTextToMarkdown(parseRichText('One.\n\nTwo.'), ' ')).toBe('One. Two.')
  })
})
