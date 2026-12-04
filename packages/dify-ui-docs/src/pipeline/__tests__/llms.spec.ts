import type { ApiPartView } from '../../data/api-reference'
import { renderToMarkdown } from 'fumadocs-core/server'
import * as React from 'react'
import { describe, expect, it } from 'vite-plus/test'
import { docsComponents } from '../../mdx/components'

const samplePart: ApiPartView = {
  name: 'Button',
  description: [[{ type: 'text', value: 'Triggers an action.' }]],
  props: [
    {
      name: 'size',
      type: "'small' | 'medium'",
      typeTokens: [{ text: "'small' | 'medium'", color: 'string' }],
      default: "'medium'",
      defaultTokens: [{ text: "'medium'", color: 'string' }],
      description: [[{ type: 'text', value: 'The button size.' }]],
      required: false,
      deprecated: false,
    },
  ],
  combinations: [],
  inherited: null,
  dataAttributes: [],
  cssVariables: [],
}

describe('asMarkdown() on docs MDX components', () => {
  it('renders ApiReference to Markdown tables and omits it in search mode', async () => {
    const element = React.createElement(docsComponents.ApiReference, {
      parts: [samplePart],
    })
    const markdown = await renderToMarkdown(element)
    expect(markdown).toContain('### Button')
    expect(markdown).toContain('`size?`')
    expect(markdown).toContain("`'medium'`")
    expect(await renderToMarkdown(element, { target: 'search' })).toBe('')
  })

  it('renders Callout as a GFM alert and keeps prose in search mode', async () => {
    const element = React.createElement(
      docsComponents.Callout,
      { type: 'note' },
      React.createElement('p', null, 'Important detail.'),
    )
    expect(await renderToMarkdown(element)).toBe('> [!NOTE]\n>\n> Important detail.')
    expect(await renderToMarkdown(element, { target: 'search' })).toBe('Important detail.')
  })

  it('renders KeyboardKeys as inline code combos', async () => {
    const element = React.createElement(docsComponents.KeyboardKeys, {
      combos: [['Shift', 'Tab'], ['Enter']],
    })
    expect(await renderToMarkdown(element)).toBe('`Shift` + `Tab`, `Enter`')
  })

  it('renders Demo as a fenced code block and omits it in search mode', async () => {
    const element = React.createElement(
      docsComponents.Demo,
      {
        src: './demos/hero.tsx',
        component: () => null,
        file: { name: 'hero.tsx', lines: 1 },
        source: 'export function Hero() { return null }',
      },
      null,
    )
    expect(await renderToMarkdown(element)).toBe(
      '```tsx title="hero.tsx"\nexport function Hero() { return null }\n```',
    )
    expect(await renderToMarkdown(element, { target: 'search' })).toBe('')
  })
})
