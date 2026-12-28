import type { RichText, RichTextInline } from '../../data/rich-text'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { RichTextInlineView, RichTextView } from '../rich-text'
import { renderWithRouter } from './router'

describe('RichTextView', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('renders duplicate inline code spans, strong elements, links, and paragraphs without React key warnings', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    const duplicatedParagraph: RichTextInline[] = [
      { type: 'text', value: 'Pass ' },
      { type: 'code', value: 'null' },
      { type: 'text', value: ' or ' },
      { type: 'code', value: 'null' },
      { type: 'text', value: ' alongside ' },
      { type: 'code', value: 'null#1' },
      { type: 'text', value: ', ' },
      { type: 'strong', children: [{ type: 'text', value: 'note' }] },
      { type: 'text', value: ' and ' },
      { type: 'strong', children: [{ type: 'text', value: 'note' }] },
      { type: 'text', value: ', and see ' },
      { type: 'link', href: '/components/button', children: [{ type: 'text', value: 'Button' }] },
      { type: 'text', value: ' or ' },
      { type: 'link', href: '/components/button', children: [{ type: 'text', value: 'Button' }] },
      { type: 'text', value: '.' },
    ]
    const value: RichText = [duplicatedParagraph, duplicatedParagraph]

    const { screen } = await renderWithRouter(
      <div data-testid="rich-text">
        <RichTextView value={value} className="docs-body" />
      </div>,
    )

    const container = screen.getByTestId('rich-text').element()
    const paragraphs = Array.from(container.querySelectorAll('p'))
    expect(paragraphs).toHaveLength(2)
    expect(paragraphs[0]!.className).toBe('docs-body')
    expect(paragraphs[0]!.textContent).toBe(
      'Pass null or null alongside null#1, note and note, and see Button or Button.',
    )
    expect(paragraphs[1]!.textContent).toBe(paragraphs[0]!.textContent)

    expect(Array.from(paragraphs[0]!.querySelectorAll('code')).map((el) => el.textContent)).toEqual(
      ['null', 'null', 'null#1'],
    )
    expect(
      Array.from(paragraphs[0]!.querySelectorAll('strong')).map((el) => el.textContent),
    ).toEqual(['note', 'note'])
    expect(Array.from(paragraphs[0]!.querySelectorAll('a')).map((el) => el.textContent)).toEqual([
      'Button',
      'Button',
    ])

    expect(consoleError).not.toHaveBeenCalled()
  })

  it('renders RichTextInlineView with repeated inline siblings cleanly', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {})
    const value: RichTextInline[] = [
      { type: 'code', value: 'value' },
      { type: 'text', value: ' vs ' },
      { type: 'code', value: 'value' },
    ]

    const { screen } = await renderWithRouter(
      <span data-testid="rich-text-inline">
        <RichTextInlineView value={value} />
      </span>,
    )

    const container = screen.getByTestId('rich-text-inline').element()
    expect(container.textContent).toBe('value vs value')
    expect(Array.from(container.querySelectorAll('code')).map((el) => el.textContent)).toEqual([
      'value',
      'value',
    ])
    expect(consoleError).not.toHaveBeenCalled()
  })
})
