import type * as TextLinkModule from '@langgenius/dify-ui/text-link'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  TextLink: {
    dataAttributes: [
      {
        name: 'data-external',
        type: null,
        description:
          'Present when the link is marked external, either explicitly or via `target="_blank"`.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof TextLinkModule>
