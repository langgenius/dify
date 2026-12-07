import type { HighlightsOptions } from 'fumadocs-core/highlight/highlights'
import { createHighlights } from 'fumadocs-core/highlight/highlights'

const highlights = createHighlights({
  themes: {
    docs: {
      name: 'Dify Docs',
      appearance: 'light',
      cssVariables: { prefix: '--docs-syntax-' },
      style: {
        'editor.foreground': 'plain',
        'editor.background': 'background',
        syntax: {
          attribute: 'attribute',
          boolean: 'constant',
          comment: 'comment',
          constant: 'constant',
          constructor: 'type',
          embedded: 'plain',
          function: 'function',
          keyword: 'keyword',
          number: 'constant',
          operator: 'punctuation',
          property: 'plain',
          punctuation: 'punctuation',
          string: 'string',
          tag: 'tag',
          'tag.component.jsx': 'type',
          'text.jsx': 'plain',
          type: 'type',
          variable: 'plain',
          'variable.special': 'keyword',
        },
      },
    },
  },
})

function docsHighlighter({
  transformers,
}: {
  transformers: NonNullable<HighlightsOptions['shikiTransformers']>
}) {
  return highlights.override({
    shikiTransformers: [
      ...transformers,
      {
        name: 'dify-ui-docs:language',
        pre(node) {
          node.properties['data-language'] = this.options.lang
          node.properties['data-lines'] = this.lines.length
        },
      },
    ],
  })
}

export { docsHighlighter }
