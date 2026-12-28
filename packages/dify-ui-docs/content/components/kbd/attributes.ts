import type * as KbdModule from '@langgenius/dify-ui/kbd'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  Kbd: {
    dataAttributes: [
      {
        name: 'data-disabled',
        type: null,
        description: 'Present when the key hint belongs to a disabled control.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof KbdModule>
