import type * as InputGroupModule from '@langgenius/dify-ui/input-group'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  InputGroupAddon: {
    dataAttributes: [
      {
        name: 'data-align',
        type: "'inline-start' | 'inline-end'",
        description: 'The visual side of the input the addon sits on.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof InputGroupModule>
