import type { ApiFunction, ApiPart } from '../../../data/api-reference'
import { describe, expect, it } from 'vite-plus/test'
import { apiReferenceToMarkdown } from '../markdown'

const part: ApiPart = {
  name: 'SelectTrigger',
  description: [[{ type: 'text', value: 'A button that opens the select popup.' }]],
  props: [
    {
      name: 'size',
      type: "'small' | 'medium'",
      default: "'medium'",
      description: [[{ type: 'text', value: 'The control height.' }]],
      required: false,
      deprecated: false,
    },
  ],
  combinations: [],
  inherited: {
    part: 'Select.Trigger',
    url: 'https://base-ui.com/react/components/select#trigger',
    props: [
      {
        name: 'className',
        type: 'string',
        default: null,
        description: [],
        required: false,
        deprecated: false,
      },
      {
        name: 'render',
        type: 'ReactElement',
        default: null,
        description: [],
        required: false,
        deprecated: false,
      },
    ],
  },
  dataAttributes: [
    {
      name: 'data-popup-open',
      type: null,
      description: [[{ type: 'text', value: 'Present when the popup is open.' }]],
    },
  ],
  cssVariables: [],
}

describe('apiReferenceToMarkdown', () => {
  it('renders a part as a heading, Markdown tables and the inherited props', () => {
    const markdown = apiReferenceToMarkdown([part])
    expect(markdown).toContain('### SelectTrigger\n\nA button that opens the select popup.')
    expect(markdown).toContain("`'small' \\| 'medium'`")
    expect(markdown).toContain("`'medium'`")
    expect(markdown).toContain(
      'Inherits `className`, `render` from [Base UI Select.Trigger](https://base-ui.com/react/components/select#trigger).',
    )
    expect(markdown).toContain('**Data attributes**')
    expect(markdown).not.toContain('**CSS variables**')
  })

  it('describes a part without own or inherited props', () => {
    expect(
      apiReferenceToMarkdown([{ ...part, props: [], inherited: null, dataAttributes: [] }]),
    ).toContain('Accepts the props of the element it renders.')
  })

  it('renders functions with signatures, parameters and return properties', () => {
    const fn: ApiFunction = {
      name: 'useMediaQuery',
      description: [[{ type: 'text', value: 'Subscribes to a CSS media query.' }]],
      signature: 'useMediaQuery(query: string, options: UseMediaQueryOptions): boolean',
      parameters: [
        {
          name: 'query',
          type: 'string',
          default: null,
          description: [[{ type: 'text', value: 'The CSS media query.' }]],
          required: true,
          deprecated: false,
        },
      ],
      returns: {
        type: 'boolean',
        description: [],
        callSignatures: [],
        members: [],
      },
    }
    const markdown = apiReferenceToMarkdown([], [fn])
    expect(markdown).toContain('### useMediaQuery')
    expect(markdown).toContain(
      '```ts\nuseMediaQuery(query: string, options: UseMediaQueryOptions): boolean\n```',
    )
    expect(markdown).toContain('**Parameters**')
    expect(markdown).toContain('`query`')
    expect(markdown).toContain('**Returns:** `boolean`')
  })
})
