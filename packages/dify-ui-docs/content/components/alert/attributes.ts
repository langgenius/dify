import type * as AlertModule from '@langgenius/dify-ui/alert'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  Alert: {
    dataAttributes: [
      {
        name: 'data-type',
        type: "'info' | 'success' | 'warning' | 'error'",
        description: 'The alert type, which sets the icon, the halo and the default role.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof AlertModule>
